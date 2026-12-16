"""Exercise classroom and schedule guards over real FastAPI HTTPS and disposable PG."""
from argparse import ArgumentParser
from contextlib import ExitStack
import json
import os
from pathlib import Path
from queue import Queue
import ssl
import subprocess
import sys
from threading import Thread
from uuid import uuid4

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_campus_full_local import events, expect, make, ROOT, rows, sign_in


def run(config, root):
    with ExitStack() as stack:
        env = {k:v for k,v in os.environ.items() if k.upper() in
               {"SYSTEMROOT","WINDIR","SYSTEMDRIVE","TEMP","TMP","PATH"}}
        server = subprocess.Popen([sys.executable,"-I","-B",str(root / "scripts/runtime/campus_full_local.py"),
            "--pg-config",str(config),"--parent-pid",str(os.getpid()),"--minutes","5",
            "--synthetic-test","--audit"], env=env, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        def stop():
            if server.poll() is None:
                server.terminate()
                server.wait(timeout=10)
        stack.callback(stop)
        log = Queue()
        def read():
            for line in server.stdout:
                log.put(json.loads(line))
        Thread(target=read,daemon=True).start()
        ready = log.get(timeout=60)
        assert ready["kind"]=="ready" and ready["mode"]=="synthetic-school"
        assert ready["origin"].startswith("https://127.0.0.1:")
        cert=Path(ready["ca_cert"]).resolve(strict=True)
        assert cert.name=="ca.pem" and cert.parent.name.startswith("guet-full-desktop-synthetic-")
        tls=ssl.create_default_context(cafile=str(cert))
        def client():
            return stack.enter_context(httpx.Client(base_url=ready["origin"],verify=tls,trust_env=False,timeout=18))
        a,b,guest=client(),client(),client()
        expect(guest.post("/api/chat",json={"message":"查询明天上午的空教室"}),401)
        expect(guest.post("/api/campus/chat",json={"message":"本地探针"}),404)
        sign_in(a,"fixture-mfa",mfa=True)
        sign_in(b,"fixture-captcha")
        suffix=uuid4().hex[:8]
        def conversation(client):
            return make(client,"parameter acceptance "+suffix)
        def turn(client,cid,question,*,formats=(),tool=None,card=False):
            with client.stream("POST","/api/chat",json={"conversation_id":cid,"message":question}) as response:
                expect(response,200)
                frames=list(events(response))
            # A same-process health barrier orders the end of the SSE and audit records.
            expect(client.get("/api/desktop/health"),200)
            logs=[]
            while True:
                item=log.get(timeout=6)
                logs.append(item)
                if item.get("kind")=="request" and item.get("path")=="/api/desktop/health":
                    break
            actual=[x["format"] for x in logs if x.get("kind")=="classroom_parameter_request"]
            hits=[x["tool"] for x in logs if x.get("kind")=="campus_parameter_handler"]
            assert actual==list(formats),(question,actual)
            assert hits==([tool] if tool else []),(question,hits)
            assert frames and frames[-1]=="DONE",question
            cards=[x["campus_result"] for x in frames if isinstance(x,dict) and "campus_result" in x]
            assert bool(cards)==card,question
            assistant="".join(x.get("content","") for x in frames if isinstance(x,dict))
            if not assistant:
                assistant=next((x["replace"] for x in reversed(frames) if isinstance(x,dict) and "replace" in x),"")
            assert assistant,question
            return assistant,cards
        owned=conversation(a)
        text,active=turn(a,owned,"查询明天上午的空教室",formats=("json_schema",),tool="classroom",card=True)
        assert active[0]["summary"]["total"]>0
        expect(b.get(f"/api/conversations/{owned}/messages"),404)
        expect(b.post("/api/chat",json={"conversation_id":owned,"message":"改成后天"}),404)
        _,continued=turn(a,owned,"改成后天",formats=("json_schema",),tool="classroom",card=True)
        assert active[0]["date"]!=continued[0]["date"] and active[0]["units"]==continued[0]["units"]
        assert len(rows(a,owned))>=4
        assert not rows(b,conversation(b))
        needed,_=turn(a,conversation(a),"查询空教室")
        assert "日期" in needed
        turn(a,conversation(a),"查询明天A教学楼的空教室",formats=("json_schema","json_object"),
             tool="classroom",card=True)
        for case in "BCD":
            turn(a,conversation(a),f"查询明天{case}教学楼的空教室",formats=("json_schema",))
        error,_=turn(a,conversation(a),"查询明天E教学楼的空教室",formats=("json_schema",),tool="classroom")
        assert "失败" in error or "异常" in error or "未能" in error
        _,empty=turn(a,conversation(a),"查询明天F教学楼的空教室",formats=("json_schema",),
                     tool="classroom",card=True)
        assert empty[0]["summary"]["total"]==0
        relogin,_=turn(a,conversation(a),"查询明天G教学楼的空教室",formats=("json_schema",),tool="classroom")
        assert "登录" in relogin
        turn(b,conversation(b),"查一下我的明天课表",tool="course")
        expect(b.post("/api/campus/course-table/sync",json={}),200)
        expect(b.post("/api/auth/logout",json={}),200)
        expect(b.get("/api/conversations"),401)
    print(json.dumps({"status":"PASS","postgres":True,"school_accounts":"synthetic","strict_https":True,
        "classroom_schema":True,"explicit_fallback":True,"guard_did_not_execute":True,
        "same_conversation":True,"other_account_denied":True,"course_no_model":True,
        "legacy_chat_unused":True,"real_services_called":False}))


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--pg-config",type=Path,required=True)
    parser.add_argument("--root",type=Path,default=ROOT)
    a=parser.parse_args()
    run(a.pg_config.resolve(strict=True),a.root.resolve(strict=True))

