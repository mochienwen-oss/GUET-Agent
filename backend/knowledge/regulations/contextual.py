"""Complete sections are evidence. Reviewed locators are retrieval inputs only."""
from dataclasses import asdict
from hashlib import sha256
from .contracts import ChildRecord, Snapshot
from .ingest import canonical, require

SCHEMA = 3

def assemble(records, diagnostics, contexts, conflicts):
    records = tuple(records)
    ids = {r.section_id for r in records}
    require(len(ids)==len(records)==len(contexts) and ids==set(contexts), "context coverage mismatch")
    keys = {(r.title,r.heading_path) for r in records}
    require(len(keys)==len(records), "ambiguous document heading")
    require(all(isinstance(c,dict) and c.get("evidence_ids") and set(c["evidence_ids"])<=ids
                and c.get("scalar_verdict") is None and c.get("official_clarification_found") is False
                for c in conflicts),"invalid source conflict")
    children = []
    for r in records:
        cue=contexts[r.section_id]
        require(isinstance(cue,str) and 0<len(cue.strip())<=500,"invalid context")
        require(0<len(r.text)<=4000 and r.heading_path and r.heading_path[0]==r.title, "incomplete section")
        search="\n".join([r.title,*[p for p in r.heading_path if p!=r.title],cue,r.text])
        children.append(ChildRecord(r.section_id,r.section_id,r.text,0,len(r.text),"complete_section",search))
    value=[SCHEMA,[asdict(r) for r in records],list(diagnostics),contexts,conflicts]
    return Snapshot(sha256(canonical(value).encode("utf8")).hexdigest(),records,tuple(diagnostics),tuple(children))

def source_notes(result,question=None):
    """Only the queried rule gets a warning; keep original, offset-addressable proof."""
    if not result.get("regulation_cards") or not question:return result
    from .dashscope_sai import _key, APPROVED_SNAPSHOT
    from .conflict_subject import matches,highlights
    from core.config import settings
    from pathlib import Path
    if not Path(settings.regulations_snapshot_path).is_file():return result
    notes=_load_notes(_key(settings.regulations_snapshot_path),APPROVED_SNAPSHOT)
    found=set();cards=[]
    for c in result['regulation_cards']:
        spans=[]
        for note in notes.get((c['title'],tuple(c['heading_path'])),()):
            code=note.split('：',1)[0]
            if not matches(code,question):continue
            evidence=highlights(code,c['text'])
            if evidence:found.add(note);spans+=evidence
        clean=[]
        for h in sorted(spans,key=lambda s:(s['start'],s['end'])):
            if not clean or h['start']>=clean[-1]['end']:clean.append(h)
        cards.append({**c,'highlights':clean[:12]} if clean else c)
    if not found:return result
    shown={(c['title'],tuple(c['heading_path'])) for c in cards}
    complete={n for n in found if {k for k,items in notes.items() if n in items}.issubset(shown)}
    if complete!=found:
        # An indexed annotation locates a second original; it is not a substitute for showing it.
        return {**result,'regulations_status':'partial','regulation_cards':cards,'source_conflict':True,
                'text':'相关原文标有尚未澄清的差异，本次资料没有收齐，不能确认唯一结论。'}
    return {**result,'regulation_cards':cards,'source_conflict':True,'text':'原件存在尚未经官方澄清的差异；不能据此确定唯一分值。'+'；'.join(sorted(found))}

from functools import lru_cache
@lru_cache(maxsize=2)
def _load_notes(sig,approved):
    import sqlite3,json
    from hashlib import file_digest
    p=sig[0]
    with p.open("rb") as stream:
        if file_digest(stream,"sha256").hexdigest()!=approved:return {}
    with sqlite3.connect(p.as_uri()+"?mode=ro&immutable=1",uri=True) as db:
        if db.execute("select schema_version from snapshot").fetchone()!=(SCHEMA,):return {}
        records={v["section_id"]:(v["title"],tuple(v["heading_path"])) for row, in db.execute("select payload from evidence") for v in (json.loads(row),)}
        out={}
        for raw, in db.execute("select payload from source_conflict order by ordinal"):
            c=json.loads(raw)
            for ident in c["evidence_ids"]:out.setdefault(records[ident],[]).append(c["code"]+"："+c["issue"])
        return out
