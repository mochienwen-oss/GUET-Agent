"""0.9.7 package smoke: real TLS/PostgreSQL/FastAPI and local BGE; fake school/provider."""
from argparse import ArgumentParser
from contextlib import ExitStack
import importlib.util
import json
import os
from pathlib import Path
from queue import Queue
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

import httpx

from verify_campus_full_local import events, expect, make, sign_in


def run(kit):
    service = kit / "runtime/service"
    script = service / "scripts/runtime/campus_full_local.py"
    helper = script.with_name("start-campus-full.py")
    sys.path.insert(0, str(helper.parent))
    spec = importlib.util.spec_from_file_location("portable_launch", helper)
    launch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launch)
    env = {k:v for k,v in os.environ.items() if k.upper() in
           {"SYSTEMROOT","WINDIR","SYSTEMDRIVE","TEMP","TMP","PATH"}}
    with TemporaryDirectory(prefix="guet-release-097-smoke-") as scratch, ExitStack() as stack:
        folder = Path(scratch)
        owned = folder / "database-state"
        launch.private_folder(owned)
        pg = stack.enter_context(launch.database(kit, owned))
        server = subprocess.Popen(
            [sys.executable,"-I","-B",str(script),"--pg-config",str(pg),
             "--parent-pid",str(os.getpid()),"--minutes","5","--synthetic-test","--audit",
             "--dashscope-live-fixture","--dashscope-direct-send",
             "--regulations-assets",str(kit/"runtime/regulations"),
             "--deps",str(kit/"runtime/rag-deps")],
            env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding="utf-8",
            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))

        def stop():
            if server.poll() is None:
                server.terminate()
                server.wait(timeout=10)

        stack.callback(stop)
        queue, audit = Queue(), []
        def read():
            for line in server.stdout:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                audit.append(row)
                if row.get("kind") == "ready":
                    queue.put(row)
        Thread(target=read,daemon=True).start()
        ready = queue.get(timeout=60)
        origin = ready["origin"]
        import ssl
        tls = ssl.create_default_context(cafile=ready["ca_cert"])
        def user():
            return stack.enter_context(httpx.Client(base_url=origin,verify=tls,trust_env=False,timeout=115))
        a,b=user(),user()
        health=a.get("/api/desktop/health")
        expect(health,200)
        assert health.json()["rag"] is True
        expect(a.post("/api/chat",json={"message":"GUET public policy"}),401)
        sign_in(a,"fixture-mfa",mfa=True)
        sign_in(b,"fixture-captcha")
        cid=make(a,"RAG smoke")
        def turn(who,id,text):
            with who.stream("POST","/api/chat",json={"conversation_id":id,"message":text,
                           "intentional_desktop_send":True}) as response:
                expect(response,200)
                rows=list(events(response))
                assert rows[-1]=="DONE",rows
                assert not any("error" in row for row in rows if isinstance(row,dict)),rows
                return [row for row in rows if isinstance(row,dict)]
        q="大学英语课程替换及成绩认定办法，成绩认定的条件是什么？"
        rows=turn(a,cid,q)
        packet=next(row for row in rows if "regulation_cards" in row)
        assert packet["regulations_status"] in {"ok","partial"},packet
        cards=packet["regulation_cards"]
        assert cards and any("大学英语" in row["title"] and "认定" in row["text"] for row in cards),cards
        assert all(set(row)=={"title","heading_path","text","highlights"} for row in cards)
        assert not any(e.get("kind") in {"desktop_model_call","dashscope_live_fixture_call"} for e in audit),audit
        for card in cards:
            for mark in card["highlights"]:
                assert card["text"][mark["start"]:mark["end"]]==mark["text"]
        history=a.get(f"/api/conversations/{cid}/messages")
        expect(history,200)
        assert history.json()[-1]["regulation_cards"]==cards
        assert b.get(f"/api/conversations/{cid}/messages").status_code in {403,404}
        denied="桂电补考一般有规定这个我知道；能拉一下我今年具体哪门安排到了另一个考区吗？"
        other=turn(a,cid,denied)
        assert any("regulation_cards" in row for row in other)
        assert not any(e.get("kind") in {"desktop_model_call","dashscope_live_fixture_call"} for e in audit),audit
        for row in other:
            if "regulation_cards" in row:
                assert all(denied not in card["text"] for card in row["regulation_cards"])
        plain=turn(a,make(a,"ordinary smoke"),"Say hello from synthetic QA.")
        assert not any("regulation_cards" in row for row in plain)
        print("GUET_RAG_097_ACCEPTANCE_OK TLS PG MFA local-BGE original-card history isolation no-cloud-regulations")


if __name__ == "__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("kit",type=Path)
    run(parser.parse_args().kit.resolve(strict=True))
