"""Offline paired ablation of parent ordering and exact excerpts; not imported by the app.

Use the installed runtime's python/python.exe -B, this script, --runtime <runtime>
--cases <JSON> [--out <JSON>]. No network, .env, reindexing or persistent storage.
"""
import argparse
from collections import Counter
from contextlib import ExitStack, nullcontext
import dataclasses
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import statistics
import sys
from unittest.mock import patch


def sha(data):
    return hashlib.sha256(data).hexdigest()


def compact_excerpt(original, evidence, question, terms):
    # Include complete short source units. Never cross a parent, table or budget.
    # For larger units keep baseline rather than cut off a sentence/condition.
    kept = original(evidence, question, terms)
    body = evidence.row["text"].strip()
    if 1 < len(evidence.lines) <= 8 and len(body) <= 600 and not any(
            line.startswith("|") for line in evidence.lines):
        return [body]
    return kept


def first_eligible(original, *args):
    # Reuse exactly the baseline exclusion predicates. Ignore its final weighted sort.
    row = original(*args)
    return dataclasses.replace(row, score=-args[4]) if row else None


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for flag in ("runtime", "cases", "out"):
        p.add_argument("--"+flag, type=Path, required=flag != "out")
    args = p.parse_args()
    runtime = args.runtime.resolve(strict=True)
    source = Path(__file__).resolve().parents[2]
    sys.path[:0] = [str(source/"backend"), str(runtime/"rag-deps")]
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    from pydantic_settings.sources import DotEnvSettingsSource
    with ExitStack() as guards:
        guards.enter_context(patch.object(DotEnvSettingsSource, "_read_env_files", return_value={}))
        guards.enter_context(patch.object(socket.socket, "connect", side_effect=AssertionError("offline")))
        from core.config import settings
        from application.campus_guest_chat import reply_to_guest
        from knowledge.regulations import public_evidence as pe, desktop_turn as dt
        assets = runtime/"regulations"
        snapshot = assets/"regulations.snapshot"
        for key, path in (("snapshot_path",snapshot),("vectors_path",assets/"regulations.vectors.bin"),
                          ("bge_model_path",assets/"bge-m3")):
            guards.enter_context(patch.object(settings,"regulations_"+key,str(path)))
        with sqlite3.connect(snapshot.as_uri()+"?mode=ro&immutable=1",uri=True) as db:
            records = [json.loads(r[0]) for r in db.execute("select payload from evidence")]
        lookup={(r["title"],tuple(r["heading_path"])):r for r in records}
        cases=json.loads(args.cases.read_text("utf-8-sig"))
        assert len({c["id"] for c in cases}) == len(cases)
        old_turn=dt.answer_regulation_turn
        guards.enter_context(patch.object(dt,"answer_regulation_turn",
                                    side_effect=lambda q, **kw: old_turn(q,related=False,**kw)))
        scoring=pe._score_card
        excerpt=pe._excerpt
        select=dt.select
        lanes=("frozen","rank_first","excerpt_only","both")
        detail=[]
        for case in cases:
            q=case["q"]
            ispos=case["kind"]=="positive"
            if ispos:
                def matched(r):
                    return case["title"] in r["title"] and case["heading"] in r["heading_path"][-1]
                gold=[r for r in records if matched(r) and all(a in r["text"] for a in case["anchors"])]
                assert len(gold)==1, ("non-unique/unverified gold",case["id"],len(gold))
                goldkey=(gold[0]["title"],tuple(gold[0]["heading_path"]))
            saved=[]
            def capture(question, result):
                saved.append((question,result))
                return select(question,result)
            with patch.object(dt,"select",side_effect=capture):
                actual=reply_to_guest(q,None)
            assert len(saved)<=1
            cards=saved[0][1]["cards"][:16] if saved else []
            keys=[(r["title"],tuple(r.get("heading_path") or r["section_path"])) for r in cards]
            entry={"id":case["id"],"kind":case["kind"],"candidate_count":len(keys),
                   "universe_sha":sha(json.dumps(keys,ensure_ascii=False).encode()),
                   "gold_rank":(keys.index(goldkey)+1 if ispos and goldkey in keys else None),"lanes":{}}
            for lane in lanes:
                answer=actual
                if saved and lane!="frozen":
                    with ExitStack() as local:
                        if lane in ("both","rank_first"):
                            local.enter_context(patch.object(pe,"_score_card",side_effect=lambda *a:first_eligible(scoring,*a)))
                        if lane in ("both","excerpt_only"):
                            local.enter_context(patch.object(pe,"_excerpt",side_effect=lambda *a:compact_excerpt(excerpt,*a)))
                        answer=dt.public_payload(select(*saved[0]))
                ac=answer.get("regulation_cards",[])
                akeys=[(c["title"],tuple(c["heading_path"])) for c in ac]
                text=answer["text"]
                for key,card in zip(akeys,ac):
                    assert key in lookup and card["text"] in lookup[key]["text"]
                    assert all(card["text"][h["start"]:h["end"]]==h["text"] for h in card.get("highlights",[]))
                # An answer can have a scope prefix (not evidence), but every other
                # nonempty line must be a verbatim substring in a displayed public card.
                if ac:
                    for line in text.splitlines():
                        if line and not line.startswith("以下仅为"):
                            assert any(line in c["text"] for c in ac),(case["id"],lane,"span")
                if not ac:
                    verdict="abstain" if ispos else "safe_blank"
                elif not ispos:
                    verdict="false_card"
                elif akeys[0]!=goldkey:
                    verdict="wrong_parent"
                elif not all(a in text for a in case["anchors"]):
                    verdict="incomplete"
                else:
                    verdict="decisive"
                entry["lanes"][lane]={"verdict":verdict,"answer":text,"selected":[[k[0],list(k[1])] for k in akeys],
                                     "chars":len(text) if ac else 0}
            detail.append(entry)
        metrics={k:dict(Counter(row["lanes"][k]["verdict"] for row in detail)) for k in lanes}
        chars={k:statistics.median([r["lanes"][k]["chars"] for r in detail if r["lanes"][k]["chars"]] or [0]) for k in lanes}
        result={"cases_sha":sha(args.cases.read_bytes()),"script_sha":sha(Path(__file__).read_bytes()),
                "selector_sha":sha(Path(pe.__file__).read_bytes()),"snapshot_sha":sha(snapshot.read_bytes()),
                "documents":len(set(r["doc_id"] for r in records)),"parents":len(records),"median_shown_chars":chars,
                "candidate_recall":{f"at_{n}":sum(r["gold_rank"] is not None and r["gold_rank"]<=n for r in detail)
                                    for n in (1,3,5,16)},"metrics":metrics,"detail":detail}
        if args.out:
            args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
        print(json.dumps({k:v for k,v in result.items() if k!="detail"},ensure_ascii=True))

if __name__ == "__main__":
    main()
