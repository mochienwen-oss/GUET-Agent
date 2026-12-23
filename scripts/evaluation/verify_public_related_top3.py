"""Offline top-3 smoke for guest and synthetic signed streaming endpoints."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import socket
import sqlite3
import sys
import time
from unittest.mock import patch


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--runtime",type=Path,required=True)
    args=p.parse_args()
    rt=args.runtime.resolve(strict=True)
    source=Path(__file__).resolve().parents[2]
    sys.path[:0]=[str(source/"backend"),str(source/"scripts/evaluation"),str(rt/"rag-deps")]
    os.environ.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1")
    from pydantic_settings.sources import DotEnvSettingsSource
    connect=socket.socket.connect
    def loop_only(sock,address):
        if (isinstance(address,tuple) and address[0] in {"127.0.0.1","::1"}
                and sys._getframe(1).f_code.co_name=="_fallback_socketpair"):
            return connect(sock,address)
        raise AssertionError("Unexpected external IO")
    with ExitStack() as stack:
        stack.enter_context(patch.object(DotEnvSettingsSource,"_read_env_files",return_value={}))
        stack.enter_context(patch.object(socket.socket,"connect",loop_only))
        from core.config import settings
        from fastapi.testclient import TestClient
        from knowledge.regulations import desktop_turn, related, public_interpretation
        from knowledge.regulations.search import HybridIndex
        from verify_campus_guest_chat import HEAD,ORIGIN,build,guest
        from verify_campus_intent_router import OfflineCampusRouter
        target=desktop_turn.answer_regulation_turn
        auth=OfflineCampusRouter()
        auth.setUp()
        stack.callback(auth.doCleanups)
        assets=rt/"regulations"
        snap=assets/"regulations.snapshot"
        for k,v in (("snapshot_path",snap),("vectors_path",assets/"regulations.vectors.bin"),
                    ("bge_model_path",assets/"bge-m3")):
            stack.enter_context(patch.object(settings,"regulations_"+k,str(v)))
        # Restore the real local answerer over the ASGI fixture's default stub.
        stack.enter_context(patch.object(desktop_turn,"answer_regulation_turn",target))
        public=stack.enter_context(TestClient(build(),base_url=ORIGIN,client=("127.0.0.1",12345)))
        cid=auth.convo()

        def events(raw):
            assert "data: [DONE]" in raw
            return [json.loads(x[6:]) for x in raw.splitlines() if x.startswith("data: ") and x!="data: [DONE]"]

        def pair(question, expected):
            g=public.post(guest.STREAM_PATH,headers=HEAD,json={"message":question})
            assert g.status_code==200,g.status_code
            guest_events=events(g.text)
            ga=guest_events[-1]["result"]
            ae=events(auth.turn(cid,question))
            ca=next(f for f in ae if "regulation_cards" in f)
            assert "".join(f.get("delta","") for f in guest_events)==ga["text"]
            assert "".join(f.get("content","") for f in ae)==ga["text"]
            assert ga["regulations_status"]==ca["regulations_status"]==expected
            assert ga["regulation_cards"]==ca["regulation_cards"]
            assert ga.get("answer_highlights",[])==ca.get("answer_highlights",[])
            return ga

        q="桂电教室借用需要什么流程？"
        # Negative and tied logits still yield all 3. Duplicate id cannot consume a slot.
        rows=[{"doc_id":"public","section_id":str(i),"title":"Synthetic "+str(i),"section_path":[str(i)],
               "text":"★段落原文 "+str(i),"highlights":[{"start":0,"end":1,"text":"★"}]} for i in range(4)]
        with patch("knowledge.regulations.service.query_regulations",return_value={
                "status":"ok","cards":[rows[0],rows[0],*rows[1:]]}) as retrieve, patch.object(
                related,"local_scores",return_value=[-9,-2,-2,-2.000001]) as rank:
            out=pair(q,"ok")
            assert [c["text"] for c in out["regulation_cards"]]==[rows[i]["text"] for i in (1,2,3)]
            assert all(c["highlights"]==rows[0]["highlights"] for c in out["regulation_cards"])
            assert [c["rank_group"] for c in out["regulation_cards"]]==["primary","primary","related"]
            assert "未生成解读" in out["text"]
            assert not any(label in out["text"] for label in ("原文依据","相关条款","查看来源","Synthetic"))
            stable_cards=out["regulation_cards"]
            assert retrieve.call_count==rank.call_count==2
            assert all(c.kwargs=={"limit":desktop_turn.RELATED_PARENT_POOL,"related":True} for c in retrieve.call_args_list)
            assert all(len(c.args[1])==4 for c in rank.call_args_list)
            with patch.object(related,"local_scores",side_effect=FileNotFoundError):
                unavailable=pair(q,"unavailable")
                assert not unavailable["regulation_cards"] and "未返回未重排" in unavailable["text"]
            with patch.object(settings,"regulations_interpreter_model_path",str(assets)), patch.object(
                    public_interpretation,"_infer",return_value=json.dumps(
                        {"notes":[{"source":1,"quote":rows[1]["text"],"note":"这里只解释测试条款。"}]})) as infer:
                generated=pair(q,"ok")
                assert generated["regulation_cards"]==stable_cards and "这里只解释测试条款。" in generated["text"]
                assert not generated.get("answer_highlights") and infer.call_count==2
                assert all(c.args[1]==q and len(c.args)==3 and len(c.args[2])==3 for c in infer.call_args_list)
                infer.return_value=json.dumps({"notes":[{"source":1,"quote":"不存在的条款引文","note":"不能显示。"}]})
                fallback=pair(q,"ok")
                assert fallback["regulation_cards"]==stable_cards and "本次未生成" in fallback["text"]
                assert "不能显示。" not in fallback["text"]
                infer.side_effect=RuntimeError("mock runtime failure")
                assert pair(q,"ok")["regulation_cards"]==stable_cards
            rank.return_value=[2.0,2.0,2.0,2.0]
            all_tied=pair(q,"ok")
            assert len(all_tied["regulation_cards"])==3 and all(c["rank_group"]=="primary" for c in all_tied["regulation_cards"])

        for stop in (InterruptedError, TimeoutError):
            with patch.object(related,"local_scores",side_effect=stop):
                try:
                    related.related_materials(q,{"status":"ok","cards":rows})
                    raise AssertionError("cancellation swallowed")
                except stop:
                    pass

        # A dense child at cosine -1 has no lexical overlap but still reaches the related pool.
        index=HybridIndex([{"child_id":"c","parent_section_id":"p","text":"xyz","start_char":0,
                            "end_char":3,"search_text":"xyz"}],[[1.0]],lambda _: [-1.0])
        assert index.rank_parents("abc",{"p":"xyz"})==[]
        assert index.rank_parents("abc",{"p":"xyz"},related=True)==["p"]

        # Prove the actual local model runs and sorts results from the unfiltered recall stage.
        with sqlite3.connect(snap.as_uri()+"?mode=ro&immutable=1",uri=True) as db:
            corpus={}
            for payload, in db.execute("SELECT payload FROM evidence"):
                row=json.loads(payload)
                corpus[row["title"],tuple(row["heading_path"])]=row["text"]
        timing=[]; raw_scores=[]; parent_lists=[]
        original_scores=related.local_scores
        def observed(question,passages):
            now=time.perf_counter()
            logits=original_scores(question,passages)
            timing.append(round(time.perf_counter()-now,3))
            raw_scores.append(logits)
            parent_lists.append(passages)
            return logits
        with patch.object(related,"local_scores",side_effect=observed), patch.object(
                HybridIndex,"select_candidates",side_effect=AssertionError("confidence gate should not run")):
            result=pair(q,"ok")
        cards=result["regulation_cards"]
        assert len(cards)==3
        assert len({(c["title"],tuple(c["heading_path"])) for c in cards})==3
        for c in cards:assert c["text"]==corpus[c["title"],tuple(c["heading_path"])]
        assert len(timing)==2 and len(set(raw_scores[0]))>1
        assert len(raw_scores[0])==len(raw_scores[1])==desktop_turn.RELATED_PARENT_POOL
        expected=[parent_lists[0][i] for i in sorted(range(len(raw_scores[0])),key=lambda i:-raw_scores[0][i])[:3]]
        actual=["\n".join([c["title"],*[h for h in c["heading_path"] if h!=c["title"]],c["text"]]) for c in cards]
        assert actual==expected and raw_scores[0]==raw_scores[1]
        values=sorted(raw_scores[0],reverse=True)[:3]
        assert [c["rank_group"] for c in cards]==["primary" if v==values[0] else "related" for v in values]
        # Privacy/session remains behind the original routing. Unknown historical version
        # and live/current validity must not reach the cross encoder.
        with patch.object(related,"local_scores",side_effect=AssertionError("blocked query scored")) as scoring:
            for x in ("我的个人综测分数是多少？","查明天的空教室","请不要查询，停下吧。"):
                g=public.post(guest.PATH,headers=HEAD,json={"message":x}).json()
                assert not g.get("regulation_cards")
                assert '"regulation_cards"' not in auth.turn(cid,x)
            assert not pair("2017年版《桂林电子科技大学教室使用管理办法》规定教室怎么借？","not_found")["regulation_cards"]
            assert not pair("《桂林电子科技大学教室使用管理办法》现在仍然有效吗？","clarify")["regulation_cards"]
            scoring.assert_not_called()
        auth.turn(cid,"明天早上有什么课？")
        auth.turn(cid,"只看教学通知")
        assert len(auth.course_calls)==len(auth.alert_calls)==1
        assert not auth.model_stream_calls and not auth.classifier.await_count
        auth.turn(cid,"桂电教室借用需要什么流程？",status=404,**{"x-test-owner":"2"})
        print(json.dumps({"stub": {"negative_logit_top3":2,"unavailable":2,"duplicates":True,"unicode_offsets":True,"exact_top_ties":True,"interpreted_pairs":1,"interpretation_failure_pairs":2},
             "real": {"endpoint_pairs":1,"corpus":len(corpus),"candidates":len(raw_scores[0]),"rerank_seconds":timing,
                      "ranking_changed_from_rrf":expected!=parent_lists[0][:3],
                      "ranked":[[c["title"],c["heading_path"][-1]] for c in cards]},
             "no_score_boundaries":5,"synthetic_personal_reads":2,"cross_owner_denied":True,"provider_calls":0},ensure_ascii=True))


if __name__=="__main__":
    main()
