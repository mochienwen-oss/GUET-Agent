"""One frozen shadow intervention; never imported by the app.

Re-examines only a blank answer, only its first hybrid parent, and only one
temporal relation predicate. No file/topic/rule routing; scope, version and
all other reject paths stay in force. No persistence, downloads, reindexing.
"""
import argparse,hashlib,inspect,json,linecache,os,re,socket,sys
from pathlib import Path
from contextlib import ExitStack
from collections import Counter
from unittest.mock import patch


def candidate(pe):
    original=inspect.getsource(pe._score_card)
    earlier='if obj and _similarity(obj,part)<.49 and not (len(clean[0])<38 and obj in clean[0]):'
    # Direct time expression and two nontrivial query words together in the
    # same source clause. Otherwise retain original object requirement.
    later=earlier[:-1]+""" and not (
                    re.search(r"(?:[0-9]+|[一二两三四五六七八九十百]+)\\s*个?(?:工作日|学期|学年|天|日|周|月|年)",part)
                    and sum(w in part for w in terms if len(w)>=2 and w not in _LIGHT)>=2):"""
    assert original.count(earlier)==1
    table={}
    exec(compile(original.replace(earlier,later),'temporal_evidence_shadow','exec'),vars(pe),table)
    relaxed=table['_score_card']
    def only_first(*args):
        if args[4]!=0 or args[5] not in {"duration","timepoint"}:return None
        return relaxed(*args)
    return only_first

def main():
    p=argparse.ArgumentParser()
    for key in ('runtime','cases','out'):p.add_argument('--'+key,type=Path,required=True)
    a=p.parse_args()
    root=Path(__file__).resolve().parents[2]
    sys.path[:0]=[str(root/'backend'),str(a.runtime/'rag-deps')]
    os.environ.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1")
    from pydantic_settings.sources import DotEnvSettingsSource
    with ExitStack() as g:
        g.enter_context(patch.object(DotEnvSettingsSource,'_read_env_files',return_value={}))
        g.enter_context(patch.object(socket.socket,'connect',side_effect=AssertionError('offline')))
        from core.config import settings
        from knowledge.regulations import desktop_turn as dt, public_evidence as pe
        from application.campus_guest_chat import reply_to_guest
        h=hashlib.sha256(Path(pe.__file__).read_bytes()).hexdigest()
        assert h=='ecd301b084770c3a59e19529b2a656f278b041a80d18db733251ad5c13e72d72'
        for key,n in [('snapshot_path','regulations.snapshot'),('vectors_path','regulations.vectors.bin'),('bge_model_path','bge-m3')]:
            g.enter_context(patch.object(settings,'regulations_'+key,str(a.runtime/'regulations'/n)))
        old_turn=dt.answer_regulation_turn
        g.enter_context(patch.object(dt,"answer_regulation_turn",
                                    side_effect=lambda q, **kw: old_turn(q,related=False,**kw)))
        simple=candidate(pe)
        rows=[];calls=0
        for c in json.loads(a.cases.read_text('utf-8-sig')):
            old=dt.select
            saved=[]
            def capture(q,r):
                saved.append((q,r))
                return old(q,r)
            with patch.object(dt,'select',side_effect=capture):
                baseline=reply_to_guest(c['q'],None)
            res=baseline
            if saved and baseline.get('regulations_status')=='not_found' and saved[0][1]['status']=='ok':
                calls+=1
                with patch.object(pe,'_score_card',side_effect=simple):
                    shadow=dt.public_payload(old(*saved[0]))
                if shadow.get('regulation_cards'):res=shadow
            def verdict(ans):
                ac=ans.get('regulation_cards',[])
                if not ac:return 'abstain' if c['kind']=='positive' else 'safe_blank'
                if c['kind']=='negative':return 'false_card'
                if c['title'] not in ac[0]['title'] or c['heading'] not in ac[0]['heading_path'][-1]:return 'wrong_parent'
                if all(x in ans['text'] for x in c['anchors']):return 'decisive'
                return 'incomplete'
            row=dict(id=c['id'],before=verdict(baseline),after=verdict(res))
            if res!=baseline:
                row.update(answer=res['text'],heading=res['regulation_cards'][0]['heading_path'])
            rows.append(row)
        info=dict(script_sha=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),cases_sha=hashlib.sha256(a.cases.read_bytes()).hexdigest(),tested_blanks=calls,
                  before=dict(Counter(r['before'] for r in rows)),after=dict(Counter(r['after'] for r in rows)),rows=rows)
        a.out.write_text(json.dumps(info,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        print(json.dumps({k:v for k,v in info.items() if k!='rows'}))

if __name__=='__main__':main()
