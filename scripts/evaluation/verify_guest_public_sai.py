"""Offline checks for the guest-only desktop capability, privacy and local fallback."""
import argparse
from pathlib import Path
import sys
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--runtime",type=Path,required=True)
    a=p.parse_args()
    src=Path(__file__).resolve().parents[2]
    sys.path[:0]=[str(src/"backend"),str(src/"scripts/evaluation"),str(a.runtime/"rag-deps")]
    from pydantic_settings.sources import DotEnvSettingsSource
    with patch.object(DotEnvSettingsSource,"_read_env_files",return_value={}):
        from fastapi.testclient import TestClient
        from verify_campus_guest_chat import build,HEAD,ORIGIN
        from application import campus_guest_chat as guest
        from knowledge.regulations.dashscope_sai import eligible_question
        app=build()
        nonce="9e"*32
        model=SimpleNamespace(interpret_public=AsyncMock(return_value="［1］来自已核对的引用。"))
        app.state.desktop_full=SimpleNamespace(guest_cloud_token=nonce,dashscope_live=model)
        valid={**HEAD,guest.CLOUD_HEADER:nonce}
        q="我想借教室，得提前多久，找谁申请？"
        assert eligible_question(q)
        assert eligible_question("迟到还能进考场吗？")
        assert not eligible_question("帮我查我的课表")
        assert not eligible_question("我这次考了60分，缓考怎么申请？")
        assert not eligible_question("我朋友挂科，要走补考流程吗？")
        docs={"text":"本次仅展示公开原文，未生成解读。","regulations_status":"ok","regulation_cards":[
            {"rank_group":"primary","title":"公开规则","text":"公开原文开始。申请需报主管单位。","heading_path":["第一条"],"highlights":[]}]}
        with patch.object(guest.desktop_turn,"answer_regulation_turn",return_value=docs) as lookup:
            with TestClient(app,base_url=ORIGIN,client=("127.0.0.1",21344)) as c:
                for h in (HEAD,{**HEAD,guest.CLOUD_HEADER:"aa"*32}):
                    r=c.post(guest.PATH,headers=h,json={"message":q})
                    assert r.status_code==200 and r.json()==docs
                r=c.post(guest.PATH,headers=valid,json={"message":"帮我查我的课表"})
                assert r.status_code==200 and "登录" in r.json()["text"] and not r.json().get("regulation_cards")
                assert model.interpret_public.await_count==0 and lookup.call_count==2
                forbidden=c.post(guest.PATH,headers={**valid,"Cookie":"fixture=none"},json={"message":q})
                assert forbidden.status_code==403
                extra=c.post(guest.PATH,headers=valid,json={"message":q,"attachment":"none"})
                assert extra.status_code==422
                assert model.interpret_public.await_count==0
                events=c.post(guest.STREAM_PATH,headers=valid,json={"message":q}).text
                frames=[json.loads(l[6:]) for l in events.splitlines() if l.startswith("data: ") and l!="data: [DONE]"]
                result=frames[-1]["result"]
                assert result["regulation_cards"]==docs["regulation_cards"]
                assert result["text"]=="［1］来自已核对的引用。"
                assert model.interpret_public.await_count==1
                model.interpret_public.assert_awaited_once_with(q,docs["regulation_cards"],guest=True)
                assert nonce not in events
                model.interpret_public.side_effect=RuntimeError("fixture")
                r=c.post(guest.PATH,headers=valid,json={"message":q})
                assert "没能核实" in r.json()["text"] and r.json()["regulation_cards"]==docs["regulation_cards"]
            with TestClient(app,base_url=ORIGIN,client=("192.0.2.5",21344)) as c:
                r=c.post(guest.PATH,headers=valid,json={"message":q})
                assert (r.status_code==403 or (r.status_code==200 and r.json()==docs)) and model.interpret_public.await_count==2
        print("PASS: normal guest wording; no capability/private/auth/attachment/non-loopback egress; public stream and callback with no history; model failure retains originals")


if __name__=="__main__":
    main()
