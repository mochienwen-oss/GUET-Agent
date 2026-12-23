"""Offline K=8/12/16 pool-size comparison on the previously sealed public gold."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import socket
import statistics
import sys
import time
from unittest.mock import patch


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--runtime",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    root=Path(__file__).resolve().parents[2]
    sys.path[:0]=[str(root/"backend"),str(a.runtime/"rag-deps")]
    os.environ.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1")
    from pydantic_settings.sources import DotEnvSettingsSource
    with ExitStack() as stack:
        stack.enter_context(patch.object(DotEnvSettingsSource,"_read_env_files",return_value={}))
        stack.enter_context(patch.object(socket.socket,"connect",side_effect=AssertionError("offline")))
        from core.config import settings
        from knowledge.regulations.service import query_regulations
        from knowledge.regulations.related import local_scores
        from conversations import campus_router, public_campus
        from hashlib import sha256
        a.runtime=a.runtime.resolve(strict=True)
        assets=a.runtime/"regulations"
        for k,v in (("snapshot_path",assets/"regulations.snapshot"),("vectors_path",assets/"regulations.vectors.bin"),
                    ("bge_model_path",assets/"bge-m3")):
            stack.enter_context(patch.object(settings,"regulations_"+k,str(v)))
        cases=root/"scripts/evaluation/fixtures/policy_evidence_holdout_v1.json"
        assert sha256(cases.read_bytes()).hexdigest()=="9e6f78cee2ee92a4725443285a21b322acc39f06f039c066d04094cec6b9b698"
        pos=[c for c in json.loads(cases.read_text("utf8")) if c["kind"]=="positive"]
        ks=(8,12,16)
        rows=[]
        timings={str(k):[] for k in ks}
        for case in pos:
            q=case["q"]
            gate=public_campus.gate(q,campus_router.plan(q))
            cards=[]
            result={"id":case["id"],"boundary":gate.kind,"k":{}}
            if gate.kind=="lookup":
                before=time.perf_counter()
                cards=query_regulations(gate.public_part or q,limit=max(ks),related=True)["cards"]
                result["recall_seconds"]=round(time.perf_counter()-before,3)
            passages=[]
            for c in cards:
                title=c["title"]
                path=c.get("heading_path") or c["section_path"]
                passages.append("\n".join([title,*[s for s in path if s!=title],c["text"]]))
            labels=[c["title"].find(case["title"])>=0 and case["heading"] in
                    (c.get("heading_path") or c["section_path"])[-1] and all(x in c["text"] for x in case["anchors"])
                    for c in cards]
            before=time.perf_counter()
            scores=local_scores(q,passages) if passages else []
            result["k16_rerank_seconds"]=round(time.perf_counter()-before,3) if passages else None
            for k in ks:
                ranked=sorted(range(min(k,len(scores))),key=lambda i:-scores[i])[:3]
                result["k"][str(k)]={"pool_size":min(k,len(scores)),"hit1":bool(ranked and labels[ranked[0]]),
                                      "hit3":any(labels[i] for i in ranked)}
            # Time each actual setting on the same three fixed warm, full-pool
            # examples. Ranking metrics above reuse per-pair logits from K=16.
            if case["id"] in {"P2","P8","P13"} and len(passages)>=max(ks):
                for k in ks:
                    before=time.perf_counter()
                    local_scores(q,passages[:k])
                    timings[str(k)].append({"id":case["id"],"seconds":round(time.perf_counter()-before,3)})
            rows.append(result)
            print(case["id"],result["boundary"],result.get("k16_rerank_seconds"),flush=True)
        out={"denominator_all":len(pos),"denominator_admitted":sum(r["boundary"]=="lookup" for r in rows),
             "metrics":{str(k):{"hit1":sum(r["k"][str(k)]["hit1"] for r in rows),
                                "hit3":sum(r["k"][str(k)]["hit3"] for r in rows),
                                "warm_rerank_only_median":statistics.median([r["seconds"] for r in timings[str(k)]])}
                        for k in ks},"warm_rerank_timing":timings,"rows":rows}
        a.out.write_text(json.dumps(out,indent=2)+"\n",encoding="utf8")
        print(json.dumps({k:v for k,v in out.items() if k!="rows"}))

if __name__=="__main__":
    main()
