"""0.9.18 targeted guest/signed policy, actual auth precondition and public-only egress."""
import argparse
import asyncio
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sys


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--runtime",type=Path,required=True)
    p.add_argument("--real-auth-summary",action="store_true")
    p.add_argument("--private-local-check",action="store_true",
                   help="Read one real-prompt analog from stdin for offline, fail-closed checks")
    opt=p.parse_args()
    rt=opt.runtime.resolve(strict=True)
    root=Path(__file__).resolve().parents[2]
    sys.path[:0]=[str(root/"backend"),str(root/"scripts/evaluation"),str(rt/"rag-deps")]
    from pydantic_settings.sources import DotEnvSettingsSource
    with patch.object(DotEnvSettingsSource,"_read_env_files",return_value={}):
        from application import campus_guest_chat as guest
        from conversations import public_campus as gate, campus_router
        from core.config import settings
        from core.errors import ApiError
        from fastapi.testclient import TestClient
        from knowledge.regulations.dashscope_sai import eligible_question
        from llm.dashscope_live import LiveModel, MODEL
        from llm.dashscope_connection import read_key, KEY_FILE, ENV_KEY
        from verify_campus_guest_chat import build, ORIGIN, HEAD
        from security.auth import require_session_token
        import httpx

        fixture_public="学生借教室开班会，该找哪个部门审批？"
        fixture_score="我四级考了458分，桂电大学英语成绩能认定成多少分？"
        auth_case="帮我查明天第三节课表"
        user_case=sys.stdin.readline().strip() if opt.private_local_check else ""
        seen=[]
        def mock_wire(req):
            data=json.loads(req.content)
            prompt=data["messages"][-1]["content"]
            assert "校园课表" in prompt and "未登录" in prompt and "没有读取数据" in prompt
            assert auth_case not in prompt and "明天" not in prompt and "第三节" not in prompt
            assert "458" not in prompt and not (user_case and user_case in prompt)
            assert data["max_tokens"]<=96 and data["temperature"]==0
            seen.append("safe real-guard result only")
            frames=[{"model":MODEL,"choices":[{"delta":{"content":"请先校园登录，再查询课表。"},"finish_reason":None}]},
                    {"model":MODEL,"choices":[{"delta":{},"finish_reason":"stop"}]}]
            return httpx.Response(200,headers={"Content-Type":"text/event-stream"},
                                  content="".join("data: "+json.dumps(x)+"\n\n" for x in frames)+"data: [DONE]\n\n")
        mock=LiveModel("offline-synthetic",transport=httpx.MockTransport(mock_wire))
        nonce="af"*32
        app=build()
        object.__setattr__(app.state.desktop_full,"guest_cloud_token",nonce)
        object.__setattr__(app.state.desktop_full,"dashscope_live",mock)
        with TestClient(app,base_url=ORIGIN,client=("127.0.0.1",19991)) as client,\
             patch.object(settings,"regulations_snapshot_path",str(rt/'regulations/regulations.snapshot')),\
             patch.object(settings,"regulations_vectors_path",str(rt/'regulations/regulations.vectors.bin')),\
             patch.object(settings,"regulations_bge_model_path",str(rt/'regulations/bge-m3')):
            def turn(text):
                x=client.post(guest.PATH,headers={**HEAD,guest.CLOUD_HEADER:nonce},json={"message":text})
                assert x.status_code==200
                return x.json()

            with patch("security.auth.require_session_token",wraps=require_session_token) as guard:
                reply=turn(auth_case)
                guard.assert_called_once()
                assert reply=={"text":"请先校园登录，再查询课表。"} and len(seen)==1
            print("PASS actual auth precondition -> 401 -> bounded provider summary without raw question")
            mock._guest_calls.clear()
            seen.clear()
            with patch.object(mock,"interpret_public",wraps=mock.interpret_public) as outward:
                example=turn(user_case or fixture_score)
                expected=("79.7328","80 分") if user_case else ("80.7912","81 分")
                assert all(x in example["text"] for x in expected),repr(example["text"])
                marks=[m['text'] for c in example['regulation_cards'] for m in c['highlights']]
                assert any('A×0.1764' in x for x in marks)
                assert not eligible_question(user_case or fixture_score)
                outward.assert_not_awaited()
                assert not seen,"private numeric inputs escaped local process"
                print("PASS exact rule table + Decimal raw result, policy rounding, and ZERO provider calls:",*expected)
            with patch.object(guest.desktop_turn,"answer_regulation_turn") as retrieval:
                for blocked in ("帮申请者李某查英语课程成绩，然后解释课程替换规定。",
                                "课程替换规定，再查李华的分数", "我的成绩，顺便查课程替换规定",
                                "四级458、六级487，按什么政策换算大学英语？"):
                    reply=turn(blocked)
                    assert not reply.get("regulation_cards") and "登录" not in reply["text"]
                assert not seen
                retrieval.assert_not_called()
            assert eligible_question(fixture_public)
            assert eligible_question("在本科考试中，提前离开试室有什么规定？")
            print("PASS mixed and third-party requests do not read records or transmit to provider")
        if opt.real_auth_summary:
            observations=[]
            cfg=rt/"service/deploy/llm-api.json"
            # Credentials stay in the existing verifier, and only the 401 label
            # generated by the real auth precondition and public service name leave.
            key=read_key(cfg,os.environ.get(ENV_KEY),KEY_FILE)
            real=LiveModel(key,observe=observations.append)
            try:
                require_session_token(SimpleNamespace(cookies={}))
            except ApiError as fault:
                observed=asyncio.run(real.explain_guest_rejection("schedule",fault))
            del key
            assert observed and "登录" in observed,observations
            assert observations and observations[-1]["http_status"]==200 and observations[-1]["outcome"]=="ok"
            print("PASS approved live provider interpreted only the verified 401:",observed)
            print(json.dumps(observations[-1],ensure_ascii=True))


if __name__=="__main__":
    main()
