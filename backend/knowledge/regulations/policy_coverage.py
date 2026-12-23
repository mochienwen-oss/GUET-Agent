"""Public policy coverage over complete ranked parent sections, never a second source of facts."""
import hashlib
import re
import unicodedata

def revision_metadata(row):
    title=unicodedata.normalize("NFKC",row["title"])
    core=re.sub(r"[(（]\s*(?:(?:19|20)\d{2}年?)?(?:修订版?|修正|试行修订)\s*[)）]$","",title)
    family="guet:"+hashlib.sha256(core.encode()).hexdigest()[:24]
    text=row["text"]
    cohorts=tuple(m[0] for m in re.finditer(r"(?:19|20)\d{2}\s*年(?:及(?:之前|之后|以前|以后))?入学[^。；\n]{1,135}[。；]",text))
    # Unknown is intentional. The issue date or an edition suffix never proves an effective date.
    return dict(document_family_id=family,revision_id=row.get("version_id"),issue_date=row.get("issue_date"),
        effective_from=row.get("effective_date") or None,effective_to=None,supersedes=None,
        applicable_scope=cohorts or None,verification_status="explicit_scope_text" if cohorts else "unverified")

def annotate_revisions(rows):
    """Named predecessors and absolute commencement are bound to specific original passages.
    Unknown dates, external predecessors and current legal status remain unknown.
    """
    from collections import defaultdict
    from datetime import date
    groups=defaultdict(list); byname=defaultdict(set)
    def identity(s):return re.sub(r'\s+','',unicodedata.normalize("NFKC",s or '')).replace('〔','(').replace('〕',')')
    for r in rows:
        vid=r.get('revision_id')
        if vid:
            groups[vid].append(r)
            byname[(identity(r['title']),identity(r.get('document_number')))].add(vid)
    regs={}
    for vid,sections in groups.items():
        scope=[];proof=[];starts=set();refs=[]
        for r in sections:
            body=r['text'];scope.extend(r.get('applicable_scope') or ())
            def ref(start,end):return {'section_id':r['section_id'],'start':start,'end':end,'quote':body[start:end]}
            for m in re.finditer(r'本(?:办法|细则|规定|规程|条例|章程|条件|标准|制度|通知|方案)[，,：:\s]*自\s*((?:19|20)\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*(?:起|开始)?\s*(?:实施|施行|生效)',body):
                try:iso=date(*map(int,m.groups())).isoformat()
                except ValueError:continue
                starts.add(iso);proof.append({'kind':'effective_from',**ref(m.start(),m.end())})
            for clause in re.finditer(r'[^。\n]{5,650}(?:同时废止|自本办法生效之日起废止)[。]?',body):
                for item in re.finditer(r'《([^》\n]{2,150})》\s*[（(]\s*([^()（）]{1,28}[〔\[(][12]\d{3}[〕\])]\s*\d{1,5}\s*号)\s*[)）]',clause[0]):
                    named,number=item.groups();hit=byname.get((identity(named),identity(number)),set())-{vid}
                    dest=next(iter(hit)) if len(hit)==1 else None
                    refs.append({'title':named,'document_number':number,'revision_id':dest,**ref(clause.start(),clause.end())})
        regs[vid]={'scope':tuple(dict.fromkeys(scope)),'starts':starts,'refs':refs,'proof':proof,'end':set()}
    for vid,reg in regs.items():
        if len(reg['starts'])==1:
            for e in reg['refs']:
                if e['revision_id']:regs[e['revision_id']]['end'].update(reg['starts'])
    for vid,sections in groups.items():
        reg=regs[vid];start=next(iter(reg['starts'])) if len(reg['starts'])==1 else None
        end=next(iter(reg['end'])) if len(reg['end'])==1 else None
        edges=tuple(dict.fromkeys(r['revision_id'] for r in reg['refs'] if r['revision_id']))
        for r in sections:
            r.update(effective_from=start,effective_to=end,supersedes=edges or None,
                supersedes_references=tuple(reg['refs']),applicable_scope=reg['scope'] or None,
                revision_evidence=tuple(reg['proof']),
                verification_status=('explicit_evidence_not_current_status' if start or reg['scope'] or reg['refs'] else 'unverified'))
            if start and not r.get('effective_date'):r['effective_date']=start
    return rows

_COHORT=re.compile(r"(?:19|20)\d{2}\s*(?:级|年入学)")
_DIMENSIONS=(
 ("admission_term",r"(?:最早|第几个|哪个|第几|何时|什么时候).{0,7}(?:学期|申请)|(?:学期|申请).{0,6}(?:最早|第几)|(?:申请|报名|入学|起始|开始)(?:的)?学期",r"(?:入学后|从|在)第[一二三四五六七八九十\d]+学期|从第.{1,3}学期"),
 ("minimum_score",r"学分绩|绩点",r"累计学分绩.{0,12}(?:不低于|达到|以上|≥|不少于)|(?:绩点|学分绩).{0,8}\d"),
 ("failed_credits",r"(?:累计|必修|挂).{0,14}(?:必修|挂|不及格|学分)|退学.{0,8}学分",r"(?:累计不及格必修课程学分|累计必修课程不及格学分).{0,18}(?:达到|超过)"),
)
def _key(c):return c['title'],tuple(c.get('heading_path',()))
def _scope(c):
    return re.search(r"(?:19|20)\d{2}\s*年(?:及(?:之前|之后|以前|以后))?入学.{0,100}(?:执行|适用)",re.sub(r"\s+","",c['text'])) is not None

def _topics(q):
    # Use the observed subject phrase, not a document-title inventory.
    from .public_evidence import _terms
    words=[t for t in _terms(q) if len(t)>=2 and t not in {'多少','几个','学期','原文','执行','办理','要求','是什么','申请','学分','正好','累计','如果','同样','当年','入学','是否'}]
    return ' '.join(sorted(set(words),key=lambda t:(q.find(t) if t in q else len(q),-len(t),t))[:8])

def needs(q):
    out=[]
    for name,when,evidence in _DIMENSIONS:
        if re.search(when,q):out.append((name,evidence))
    if _COHORT.search(q) and re.search(r"执行|适用|退学|不同|范围|学分|依据|按",q):out.append(("cohort",None))
    return out

def branches(q,base):
    """Expand only missing dimensions; exact edition/validity inquiries are not generalized."""
    from .regulation_intent import classify_regulation_intent
    if classify_regulation_intent(q).status!='policy':return []
    need=needs(q)
    if len(need)<2:return []
    text=" ".join(c['text'] for c in base)
    subject=_topics(q)
    if not subject:return []
    out=[]
    for name,pattern in need:
        if name=='cohort':
            if any(_scope(c) for c in base):continue
            branch=f"{subject} 入学年级适用范围 及之前入学不执行 及之后入学按照本细则执行"
        elif re.search(pattern,re.sub(r"\s+","",text)):continue
        elif name=='admission_term':branch=f"{subject} 入学后第几学期开始申请修读"
        elif name=='minimum_score':branch=f"{subject} 申请条件 主修专业累计学分绩不低于"
        else:branch=f"{subject} 学业退学 累计不及格必修课程学分达到或超过"
        # This lane asks for the actual transition/condition text. Do not
        # silently promote an issuance year into a verified edition or effective date.
        branch=re.sub(r"((?:19|20)\d{2})年?(?:修订)?版",r"\1",branch)
        out.append((name,branch))
    return out[:2]

_ASK=re.compile(r"什么|哪些?|怎样|如何|谁|几|多久|多少|是否|能否|能不能|有没有|可不可以|何时|何处|何人|如何|要求|条件|办理时限")
_GENERIC={'需要','学生','学校','结果','哪个','哪些','多少','部门','规定','申请','以及','还是','何时','什么','能否','应该','课程','条件','是否','要求','能不能','可以','只问','不能','多久','分别','工作日','桂电','原文','几个','办理','有没有'}

def _facets(question):
    from .public_evidence import _terms
    clauses=[v.strip() for v in re.split(r"[？?；;，,]|以及|另外(?:还)?|同时(?:还)?|又(?=得|须|需要|要|是)|还要(?=查|问|知道)",question) if v.strip()]
    facets=[]
    for clause in clauses:
        if len(clause)>80 or not _ASK.search(clause):continue
        terms=sorted({t for t in _terms(clause) if len(t)>=2 and t not in _GENERIC},key=lambda t:(clause.find(t) if t in clause else 90,-len(t),t))
        if len(terms)>=2:facets.append((clause,terms[:7]))
    return facets[:3] if 1<len(facets)<=3 else []

def general_coverage(question,base,lookup):
    """Separate independently asked clauses; don't substitute raw score for proof of scope.
    Preserve all existing sections unless a missing facet gets a better verified original.
    """
    if base.get('regulations_status') not in ('ok','partial') or len(needs(question))>=2:return base
    fs=_facets(question)
    if not fs:return base
    from .dashscope_sai import eligible_question
    if not eligible_question(question):return base
    cards=base['regulation_cards']
    def rank(card,terms):
        body=unicodedata.normalize("NFKC",card['text']+' '+ ' '.join(card['heading_path']))
        return sum(min(4,len(t)) for t in terms if t in body)
    chosen=[];changed=False;incomplete=False
    for clause,terms in fs:
        present=max(cards,key=lambda v:rank(v,terms))
        initial=rank(present,terms);maximum=sum(min(4,len(t)) for t in terms)
        if initial*2>=maximum:chosen.append(present);continue
        subject=' '.join(fs[0][1][:2]) if clause!=fs[0][0] else ''
        branch=lookup((subject+' '+clause).strip())
        options=branch.get('regulation_cards') or []
        best=max(options,key=lambda v:rank(v,terms),default=present)
        if rank(best,terms)>=initial+2 and rank(best,terms)*2>=maximum:
            chosen.append(best);changed=changed or _key(best) not in {_key(c) for c in cards}
        else:
            chosen.append(present);incomplete=True
    if not changed:
        return {**base,'regulations_status':'partial'} if incomplete else base
    out=[];keys=set()
    for c in [*chosen,*cards]:
        if len(out)<3 and _key(c) not in keys:out.append(c);keys.add(_key(c))
    return {**base,'regulations_status':'partial' if incomplete else base['regulations_status'],
        'regulation_cards':[{**c,'rank_group':'primary' if i==0 else 'related'} for i,c in enumerate(out)]}

def cover_reviewed_conflicts(question,result,lookup):
    """Follow a reviewed same-publication provenance link only within a new full-corpus K8 lane.

    A shared example page may have many annotations. Only the explicitly requested rule
    can nominate a sibling heading; a nearby score or another document cannot be pulled in.
    """
    if not re.search(r'正文|表格?|示例|样例|例子|重叠|两处|两个|不同|差异|一致|各写',question):return result
    from .contextual import _load_notes
    from .dashscope_sai import _key as file_key,APPROVED_SNAPSHOT
    from .conflict_subject import matches,highlights
    from core.config import settings
    if result.get('regulations_status') not in ('ok','partial'):return result
    cards=result['regulation_cards']
    try:notes=_load_notes(file_key(settings.regulations_snapshot_path),APPROVED_SNAPSHOT)
    except (OSError,ValueError,TypeError):return result
    found={}
    for card in cards:
        for note in notes.get(_key(card),()):
            code,_,detail=note.partition('：')
            if matches(code,question) and highlights(code,card['text']):found[(card['title'],note)]=detail
    if not found:return result
    keys={_key(c) for c in cards};needed=[];missing=False
    for (title,note),detail in found.items():
        code=note.split('：',1)[0]
        targets=[k for k,issues in notes.items() if k[0]==title and note in issues]
        if len(targets)>3:missing=True
        for target in targets[:3]:
            hit=next((c for c in cards if _key(c)==target),None)
            if not hit:
                # No scalar from the annotation enters retrieval: source object and certified heading only.
                topic=re.split(r'[，,；;]',detail,maxsplit=1)[0]
                query=topic+' '+target[1][-1]
                lane=lookup(query,preferred={target})
                hit=next((c for c in lane.get('regulation_cards',[]) if _key(c)==target),None)
            if hit and highlights(code,hit['text']):needed.append(hit)
            else:missing=True
    if not needed or (not missing and all(_key(c) in keys for c in needed)):return result
    selected=[];seen=set()
    for c in [*needed,*cards]:
        if _key(c) not in seen and len(selected)<3:selected.append(c);seen.add(_key(c))
    return {**result,'regulations_status':'partial' if missing else result['regulations_status'],
        'regulation_cards':[{**c,'rank_group':'primary' if not i else 'related'} for i,c in enumerate(selected)]}

def compose_coverage(q,base,lookup):
    initial=base.get('regulation_cards',[])
    if base.get('regulations_status') not in ('ok','partial'):return base
    required=needs(q)
    lanes=branches(q,initial)
    if not lanes:return base
    candidates=list(initial); primary=[]
    for name,query in lanes:
        result=lookup(query)
        pool=result.get('regulation_cards',[])
        if not pool:continue
        pred=next((e for n,e in required if n==name),None)
        choices=[c for c in pool if (_scope(c) if name=='cohort' else re.search(pred,re.sub(r"\s+","",c['text'])))]
        if choices:primary.append((name,choices[0]))
        candidates+=pool
    if not primary:return base
    selected=[]
    def add(c):
        if c and _key(c) not in {_key(x) for x in selected} and len(selected)<3:selected.append(c)
    scoped=next((c for name,c in primary if name=='cohort'),None)
    complete=True
    for name,pat in required:
        pool=sorted(candidates,key=lambda c: bool(scoped and c['title']!=scoped['title']))
        match=next((c for n,c in primary if n==name),None) or next((c for c in pool
           if (_scope(c) if name=='cohort' else re.search(pat,re.sub(r"\s+","",c['text'])))),None)
        if match:add(match)
        else:complete=False
    for c in initial:add(c)
    return {**base,'regulations_status':'ok' if complete else 'partial',
            'regulation_cards':[{**v,'rank_group':'primary' if i==0 else 'related'} for i,v in enumerate(selected)]}
