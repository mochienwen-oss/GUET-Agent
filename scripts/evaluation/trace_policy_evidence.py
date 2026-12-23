"""Post-hoc localization only; compare_policy_evidence.py is the sealed experiment."""
import argparse,inspect,json,linecache,os,socket,sys
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--runtime",type=Path,required=True)
    p.add_argument("--cases",type=Path,required=True)
    a=p.parse_args()
    root=Path(__file__).resolve().parents[2]
    sys.path[:0]=[str(root/"backend"),str(a.runtime/"rag-deps")]
    os.environ.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1")
    from pydantic_settings.sources import DotEnvSettingsSource
    with ExitStack() as guard:
        guard.enter_context(patch.object(DotEnvSettingsSource,"_read_env_files",return_value={}))
        guard.enter_context(patch.object(socket.socket,"connect",side_effect=AssertionError("offline")))
        from core.config import settings
        from application.campus_guest_chat import reply_to_guest
        from knowledge.regulations import public_evidence as e,desktop_turn as dt
        from conversations import campus_router,public_campus
        for key,n in [("snapshot_path","regulations.snapshot"),("vectors_path","regulations.vectors.bin"),("bge_model_path","bge-m3")]:
            guard.enter_context(patch.object(settings,"regulations_"+key,str(a.runtime/"regulations"/n)))
        old_turn=dt.answer_regulation_turn
        guard.enter_context(patch.object(dt,"answer_regulation_turn",
                                    side_effect=lambda q, **kw: old_turn(q,related=False,**kw)))
        score=e._score_card
        src,_=inspect.getsourcelines(score)
        for c in json.loads(a.cases.read_text('utf8')):
            if c['kind']!='positive':continue
            q=c['q']
            decision=public_campus.gate(q,campus_router.plan(q))
            rec=dict(id=c['id'],service_gate=decision.kind,gold_score_or_filter=None)
            def traced(*args):
                r=args[3]
                if not(c["title"] in r["title"] and c["heading"] in (r.get("heading_path") or r["section_path"])[-1]):
                    return score(*args)
                def trace(fr,ev,arg):
                    if fr.f_code is not score.__code__:return
                    if ev=='return':
                        loc=fr.f_locals
                        rec['gold_score_or_filter']=dict(line=fr.f_lineno,value=arg.score if arg else None,
                          prior=linecache.getline(fr.f_code.co_filename,fr.f_lineno-1).strip(),rank=args[4]+1,
                          terms=list(args[1]),facet=args[5],missing=loc.get("missing"),obj=loc.get("obj"),nums=loc.get("nums"))
                    return trace
                sys.settrace(trace)
                try:return score(*args)
                finally:sys.settrace(None)
            with patch.object(e,"_score_card",side_effect=traced):
                ans=reply_to_guest(q,None)
            rec['result']=ans.get('regulations_status')
            print(json.dumps(rec,ensure_ascii=True),flush=True)

if __name__=='__main__':main()
