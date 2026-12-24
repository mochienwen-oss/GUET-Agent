"""Source-bound edition metadata; no query construction or retrieval."""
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

IDENTITY_FIELDS = ("doc_id", "version_id", "section_id")

def source_key(row):
    """Identity of the original edition+section, never a display title or a text hash."""
    return (row.get("doc_id"), row.get("version_id") or row.get("version"), row.get("section_id"))

def public_identity(row):
    values = source_key(row)
    if all(isinstance(v,str) and 0 < len(v) <= 256 and v.strip() and v.isprintable() for v in values):
        return dict(zip(IDENTITY_FIELDS, values))
    return {}

def source_content(row):
    return (row.get("title"),tuple(row.get("heading_path") or row.get("section_path") or ()),row.get("text"))

def incomplete_identity(row):
    return any(k in row for k in (*IDENTITY_FIELDS,"version")) and not public_identity(row)

def unresolved_source():
    return {"text":"条款的来源版本或内容无法唯一核实，不能把它们当成同一条原文。",
            "regulations_status":"clarify","regulation_cards":[]}
