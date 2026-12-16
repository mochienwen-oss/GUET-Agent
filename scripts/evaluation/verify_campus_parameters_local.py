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
        def turn(client,cid,question,*,tool=None,card=False):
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
            assert actual==[],(question,"unexpected classroom model extraction")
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
        text,active=turn(a,owned,"查询明天上午的空教室",tool="classroom",card=True)
        assert active[0]["summary"]["total"]>0
        expect(b.get(f"/api/conversations/{owned}/messages"),404)
        expect(b.post("/api/chat",json={"conversation_id":owned,"message":"改成后天"}),404)
        turn(a,owned,"\u6539\u6210\u540e\u5929")
        _,continued=turn(a,owned,"\u67e5\u540e\u5929\u4e0a\u5348\u7684\u7a7a\u6559\u5ba4",tool="classroom",card=True)
        assert active[0]["date"]!=continued[0]["date"] and active[0]["units"]==continued[0]["units"]
        saved = rows(a,owned)
        assert len(saved) >= 4 and all("_classroom_task_id" not in (row.get("answer") or {}) for row in saved)
        assert not rows(b,conversation(b))
        # Rapid new queries on the same conversation can share the task clock's second.
        selected = conversation(a)
        for building in ("H教学楼", "J教学楼"):
            turn(a, selected, f"查询明天{building}的空教室", tool="classroom", card=True)
        missing,_=turn(a,selected,"\u67e5J\u6559\u5b66\u697c\u7b2c3\u30015\u30018\u8282\u7684\u7a7a\u6559\u5ba4")
        assert "\u65e5\u671f" in missing
        _, narrower = turn(a,selected,"\u660e\u5929",tool="classroom",card=True)
        assert narrower[0]["query"]["building"] == "J\u6559\u5b66\u697c" and narrower[0]["units"] == ["3","5","8"]
        for text, field, value in (
            ("查明天第3节空教室", "units", ["3"]),
            ("查明天第三至第五节空教室", "units", ["3", "4", "5"]),
            ("查明天的空教室，教室类型为：机房", "room_type", "机房"),
            ("查询2026-12-21至2026-12-27的空教室，周一、周三", "weekdays", ["1", "3"]),
        ):
            _, cards = turn(a, conversation(a), text, tool="classroom", card=True)
            assert cards[0]["query"][field] == value
        for text, expected in (("查询明天到的空教室","日期"),("查明天第13节空教室","节次"),
                               ("查明天尧山校区空教室","花江校区"),("查明天带蓝牙设备的空教室","条件")):
            rejected, _ = turn(a, conversation(a), text)
            assert expected in rejected or "\u67e5\u8be2\u65e5\u671f" in rejected
        needed,_=turn(a,conversation(a),"查询空教室")
        assert "日期" in needed
        turn(a,conversation(a),"查询明天A教学楼的空教室",
             tool="classroom",card=True)
        for case in "BCD":
            turn(a,conversation(a),f"查询明天{case}教学楼的空教室",tool="classroom",card=True)
        error,_=turn(a,conversation(a),"查询明天E教学楼的空教室",tool="classroom")
        assert "失败" in error or "异常" in error or "未能" in error
        _,empty=turn(a,conversation(a),"查询明天F教学楼的空教室",
                     tool="classroom",card=True)
        assert empty[0]["summary"]["total"]==0
        relogin,_=turn(a,conversation(a),"查询明天G教学楼的空教室",tool="classroom")
        assert "登录" in relogin
        turn(b,conversation(b),"查一下我的明天课表",tool="course")
        unreadable, _ = turn(b,conversation(b),"查一下从明天开始的课表")
        assert "日期" in unreadable
        expect(b.post("/api/campus/course-table/sync",json={}),200)
        expect(b.post("/api/auth/logout",json={}),200)
        expect(b.get("/api/conversations"),401)
    print(json.dumps({"status":"PASS","postgres":True,"school_accounts":"synthetic","strict_https":True,
        "classroom_local_validation":True,"model_extraction_skipped":True,"guard_did_not_execute":True,
        "same_conversation":True,"other_account_denied":True,"course_no_model":True,
        "legacy_chat_unused":True,"real_services_called":False}))


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("--pg-config",type=Path,required=True)
    parser.add_argument("--root",type=Path,default=ROOT)
    a=parser.parse_args()
    run(a.pg_config.resolve(strict=True),a.root.resolve(strict=True))

