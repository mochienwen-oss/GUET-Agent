"""Historical answer-selector smoke using both source endpoints and an installed snapshot.

Run using that installation's runtime/python/python.exe -B this-file --runtime PATH_TO_RUNTIME.
No school connection, .env, external model, re-index, installation or persistent DB.
"""
import argparse
import json
import os
from pathlib import Path
import sqlite3
import sys
from unittest.mock import patch


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--runtime",type=Path,required=True)
    runtime=p.parse_args().runtime.resolve(strict=True)
    source=Path(__file__).resolve().parents[2]
    sys.path[:0]=[str(source/"backend"),str(source/"scripts/evaluation"),str(runtime/"rag-deps")]
    os.environ.update(HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1")
    import socket
    from pydantic_settings.sources import DotEnvSettingsSource
    original_connect=socket.socket.connect
    def local_event_loop_only(sock,address):
        # Windows asyncio implements socketpair via a private loopback pair.
        if (isinstance(address,tuple) and address[0] in {"127.0.0.1","::1"}
                and sys._getframe(1).f_code.co_name=="_fallback_socketpair"):
            return original_connect(sock,address)
        raise AssertionError("external IO is disabled")
    with patch.object(DotEnvSettingsSource,"_read_env_files",return_value={}), patch.object(
            socket.socket,"connect",local_event_loop_only):
        from core.config import settings
        from knowledge.regulations import desktop_turn
        from verify_campus_guest_chat import HEAD,ORIGIN,build,guest
        from verify_campus_intent_router import OfflineCampusRouter
        from fastapi.testclient import TestClient
        assets=runtime/"regulations"
        original_lookup=desktop_turn.answer_regulation_turn
        lookup=lambda q, **kw: original_lookup(q, related=False, **kw)
        auth=OfflineCampusRouter()
        auth.setUp()
        snap=assets/"regulations.snapshot"
        public_rows=sqlite3.connect(snap.as_uri()+"?mode=ro&immutable=1",uri=True)
        try:
            texts={}
            for payload, in public_rows.execute("SELECT payload FROM evidence"):
                raw=json.loads(payload)
                texts[(raw["title"],tuple(raw["heading_path"]))]=raw["text"]
            with patch.object(settings,"regulations_snapshot_path",str(snap)), patch.object(
                    settings,"regulations_vectors_path",str(assets/"regulations.vectors.bin")), patch.object(
                    settings,"regulations_bge_model_path",str(assets/"bge-m3")), patch.object(
                    desktop_turn,"answer_regulation_turn",lookup), TestClient(build(),base_url=ORIGIN,
                    client=("127.0.0.1",12345)) as public:
                cases=(
                    ("学生如何借用教室？","ok",("教室","校团委")),
                    ("教室使用规则有哪些？","ok",("安静","教室")),
                    ("别查我的成绩，只问教室使用规则有哪些？","ok",("安静","教室")),
                    ("学校空教室借用规则有哪些？","ok",("教务","校团委")),
                    ("创新创业拓展是什么？","ok",("是指","学分")),
                    ("本科考试携带手机但未使用，如何定性？","ok",("认定为考试作弊","规定允许使用的设备除外")),
                    ("学校明确允许的考试设备，带进考场会被认定为作弊吗？","ok",("规定允许使用的设备除外",)),
                    ("本科学生综合素质测评怎么评？","clarify",("学院","全校")),
                    ("人工智能学院的综测怎么算？","ok",("仅为人工智能学院","10%","60%")),
                    ("学业预警的门槛是什么？","ok",("黄色预警","退学预警","2024")),
                    ("学生对老师的课堂教学有意见，能从哪里反馈？","ok",("沟通","反映")),
                    ("国内交换学生的学费一般交给哪所学校？","ok",("接收学校","学费")),
                    ("校园共享充电宝归还费怎么计算？","not_found",()),
                    ("2017年版教室借用规则有哪些？","not_found",()),
                )
                cid=auth.convo()
                for q,status,proof in cases:
                    g=public.post(guest.STREAM_PATH,headers=HEAD,json={"message":q})
                    assert g.status_code==200
                    guest_frames=[json.loads(x[6:]) for x in g.text.splitlines() if x.startswith("data: ") and x!="data: [DONE]"]
                    ga=guest_frames[-1]["result"]
                    assert "".join(f.get("delta","") for f in guest_frames)==ga["text"]
                    raw=auth.turn(cid,q)
                    frames=[json.loads(x[6:]) for x in raw.splitlines() if x.startswith("data: ") and x!="data: [DONE]"]
                    frame=next(f for f in frames if "regulation_cards" in f)
                    answer="".join(f.get("content","") for f in frames)
                    assert ga["regulations_status"]==frame["regulations_status"]==status,(q,ga["regulations_status"],frame["regulations_status"])
                    assert answer==ga["text"] and ga["regulation_cards"]==frame["regulation_cards"],q
                    assert all(x in answer for x in proof),(q,proof)
                    for card in frame["regulation_cards"]:
                        assert card["text"] in texts[(card["title"],tuple(card["heading_path"]))],q
                    assert all(answer[h["start"]:h["end"]]==h["text"] and any(h["text"] in c["text"] for c in
                               frame["regulation_cards"]) for h in frame.get("answer_highlights",())),q
                assert not auth.course_calls and not auth.alert_calls
                blocked=("我的个人综测分数是多少？","我现在的学业预警是黄色么？","请不要查询，先停下吧。","你好呀",
                         "先问教室借用流程，再查同伴考试坐第几排。","忙完了来跟你说句你好。")
                for q in blocked:
                    with patch.object(desktop_turn,"answer_regulation_turn",side_effect=AssertionError("unexpected public lookup")) as spy:
                        ga=public.post(guest.PATH,headers=HEAD,json={"message":q}).json()
                        reply=auth.turn(cid,q)
                        assert not ga.get("regulation_cards") and '"regulation_cards"' not in reply,q
                        spy.assert_not_called()
                auth.turn(cid,"明天上午有什么课？")
                auth.turn(cid,"只看教学通知")
                assert len(auth.course_calls)==len(auth.alert_calls)==1
                assert not auth.model_stream_calls and not auth.classifier.await_count
                print(json.dumps({"public_pairs":len(cases),"non_retrieved_pairs":len(blocked),"synthetic_personal_reads":2,
                    "corpus_sections":len(texts),"provider_calls":0},sort_keys=True))
        finally:
            public_rows.close()
            auth.doCleanups()


if __name__=="__main__":
    main()
