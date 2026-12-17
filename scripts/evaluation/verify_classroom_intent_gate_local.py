"""Synthetic end-to-end classroom intent-gate QA over original FastAPI HTTPS and disposable PG."""
import argparse
from contextlib import ExitStack
from datetime import datetime, timedelta
import importlib.util
import json
import os
from pathlib import Path
from queue import Queue
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
from zoneinfo import ZoneInfo

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_campus_full_local import events, expect, make, sign_in, ROOT


def run(origin_tree, kit, mode_flags, date_event, handler_event, model_event, direct):
    script = origin_tree / "scripts/runtime/campus_full_local.py"
    helper = script.with_name("start-campus-full.py")
    sys.path.insert(0, str(helper.parent))
    spec = importlib.util.spec_from_file_location("gate_qa_launcher",helper)
    launch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launch)
    env = {k:v for k,v in os.environ.items() if k.upper() in
           {"SYSTEMROOT","WINDIR","SYSTEMDRIVE","TEMP","TMP","PATH"}}
    env["PYTHONIOENCODING"] = "utf-8"

    with TemporaryDirectory(prefix="guet-gate-synthetic-") as folder, ExitStack() as stack:
        owned = Path(folder) / "db"
        launch.private_folder(owned)
        pg = stack.enter_context(launch.database(kit,owned))
        def boot(extra):
            server = subprocess.Popen(
                [sys.executable,"-I","-B",str(script),"--pg-config",str(pg),
                 "--parent-pid",str(os.getpid()),"--minutes","3",
                 "--synthetic-test","--audit",*extra],
                 env=env,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding="utf-8",
                 creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            def stop():
                if server.poll() is None:
                    server.terminate()
                    server.wait(timeout=10)
            stack.callback(stop)
            log=Queue()
            def read():
                for line in server.stdout:
                    log.put(json.loads(line))
            Thread(target=read,daemon=True).start()
            ready=log.get(timeout=50)
            assert ready["kind"]=="ready" and ready["mode"]=="synthetic-school"
            assert ready["origin"].startswith("https://127.0.0.1:")
            cert=Path(ready["ca_cert"]).resolve(strict=True)
            assert cert.name=="ca.pem" and cert.parent.name.startswith("guet-full-desktop-synthetic-")
            tls=ssl.create_default_context(cafile=str(cert))
            def client():
                return stack.enter_context(httpx.Client(base_url=ready["origin"],verify=tls,trust_env=False,timeout=18))
            def barrier(c):
                expect(c.get("/api/desktop/health"),200)
                batch=[]
                while True:
                    item=log.get(timeout=6)
                    batch.append(item)
                    if item.get("kind")=="request" and item.get("path")=="/api/desktop/health":
                        return batch
            return client,barrier

        client,barrier=boot(["--dashscope-live-fixture","--dashscope-direct-send"] if direct else mode_flags)
        a,b,guest=client(),client(),client()
        def counters(batch):
            return ([e for e in batch if e.get("kind")==date_event],
                    [e for e in batch if e.get("kind")==handler_event and e.get("tool","classroom")=="classroom"],
                    [e for e in batch if e.get("kind") in {model_event,"desktop_model_call"}])
        def deny(c, body, status):
            if direct: body={**body,"intentional_desktop_send":True}
            expect(c.post("/api/chat",json=body),status)
            assert not any(counters(barrier(c))),"Denied request reached a classroom stage"

        question="\u67e5\u8be2\u660e\u5929\u4e0a\u5348\u7684\u7a7a\u6559\u5ba4"
        deny(guest,{"message":question},401)
        expect(guest.post("/api/campus/chat",json={"message":question}),404)
        sign_in(a,"fixture-mfa",mfa=True)
        sign_in(b,"fixture-captcha")
        def conv(c):
            return make(c,"Synthetic classroom intent gate")

        def turn(c,cid,text,*,parses=False,tool=False,ordinary=False,retry=None):
            body={"conversation_id":cid,"message":text}
            if direct: body["intentional_desktop_send"]=True
            if retry is not None:
                body["retry_message_id"]=retry
            with c.stream("POST","/api/chat",json=body) as response:
                expect(response,200)
                frames=list(events(response))
            parsed,hits,models=counters(barrier(c))
            if parses is not None: assert bool(parsed)==parses,(text,len(parsed))
            assert len(hits)==int(tool),(text,"school-handler count",len(hits))
            if not ordinary: assert not models,(text,"classroom model dispatched")
            assert frames and frames[-1]=="DONE",text
            content="".join(e.get("content","") for e in frames if isinstance(e,dict)) or next(
                (e["replace"] for e in reversed(frames) if isinstance(e,dict) and "replace" in e),"")
            assert content,text
            if ordinary:
                assert not any(isinstance(e,dict) and "campus_result" in e for e in frames)
            return frames,content

        for text in ("\u660e\u5929\u8981\u4e0b\u96e8\uff0c\u6211\u5f97\u5e26\u4f1e\u3002", "\u628a\u2018\u67e5\u8be2\u660e\u5929\u7684\u7a7a\u6559\u5ba4\u2019\u7ffb\u8bd1\u6210\u82f1\u8bed\u3002",
                     "\u89e3\u91ca\u201c\u67e5\u8be2\u660e\u5929\u7684\u7a7a\u6559\u5ba4\u201d\u8fd9\u53e5\u8bdd\u3002", "\u4e0d\u7528\u67e5\u660e\u5929\u7684\u7a7a\u6559\u5ba4\u3002",
                     "\u5982\u679c\u6211\u8ba9\u4f60\u67e5\u660e\u5929\u7684\u7a7a\u6559\u5ba4\uff0c\u4f60\u4f1a\u600e\u4e48\u505a\uff1f"):
            turn(a,conv(a),text,ordinary=True)
        if direct:
            _,refusal=turn(a,conv(a),question)
            assert question not in refusal
            _,text=turn(a,conv(a),"Give me a neutral greeting.",ordinary=True)
            assert "Give me a neutral greeting." in text
            print(json.dumps({"status":"PASS","normalDirectClassroomBlocked":True,
                              "ordinaryDirectUnchanged":True,"realServicesCalled":False}))
            return
        today=datetime.now(ZoneInfo("Asia/Shanghai")).date()
        tomorrow=(today+timedelta(days=1)).isoformat()
        start=today+timedelta(days=7-today.weekday())
        end=start+timedelta(days=6)
        owned_cid=conv(a)
        successful,_=turn(a,owned_cid,question,parses=True,tool=True)
        card=next(e["campus_result"] for e in successful if isinstance(e,dict) and "campus_result" in e)
        assert card["query"]["start_date"]==tomorrow
        last=next(e["message_id"] for e in successful if isinstance(e,dict) and "message_id" in e)
        retry=a.post("/api/chat",json={"conversation_id":owned_cid,"message":"","retry_message_id":last})
        assert retry.status_code in {200,400,409,422},retry.status_code
        assert not any(counters(barrier(a))),"Classroom retry was executed without fresh intent"
        deny(b,{"conversation_id":owned_cid,"message":"\u6539\u6210\u540e\u5929"},404)
        span,_=turn(a,conv(a),f"\u67e5\u8be2{start}\u81f3{end}\u5468\u4e00\u3001\u5468\u4e09\u3001\u5468\u4e94\u7684\u7a7a\u6559\u5ba4",parses=True,tool=True)
        window=next(e["campus_result"]["query"] for e in span if isinstance(e,dict) and "campus_result" in e)
        assert (window["start_date"],window["end_date"],window["weekdays"])==(str(start),str(end),["1","3","5"])
        for shorthand,weekdays in (
            ("查下周一、三、五第3节的空教室",["1","3","5"]),
            ("查下周一、二的第3节空教室",["1","2"]),
        ):
            span,_=turn(a,conv(a),shorthand,parses=True,tool=True)
            window=next(e["campus_result"]["query"] for e in span if isinstance(e,dict) and "campus_result" in e)
            assert (window["start_date"],window["end_date"],window["weekdays"])==(str(start),str(start+timedelta(days=int(weekdays[-1])-1)),weekdays),(shorthand,window)
            assert window["units"]==["3"],(shorthand,window)
        pending=conv(a)
        _,reply=turn(a,pending,"\u67e5\u8be2\u7a7a\u6559\u5ba4",parses=True)
        assert "\u65e5\u671f" in reply
        turn(a,conv(a),"\u660e\u5929",ordinary=True)
        turn(a,pending,"\u660e\u5929",parses=True,tool=True)
        for text in ("\u67e5\u8be2\u660e\u5929\u6216\u8005\u540e\u5929\u7684\u7a7a\u6559\u5ba4", "\u67e5\u8be2\u4ece\u660e\u5929\u5f00\u59cb\u7684\u7a7a\u6559\u5ba4"):
            _,reply=turn(a,conv(a),text,parses=None)
            assert "\u65e5\u671f" in reply or "\u786e\u8ba4" in reply or "\u54ea\u5929" in reply,(text,reply)
        interrupted=conv(a)
        turn(a,interrupted,"\u67e5\u8be2\u7a7a\u6559\u5ba4",parses=True)
        turn(a,interrupted,"\u5e2e\u6211\u5199\u4e00\u5c01\u666e\u901a\u95ee\u5019\u90ae\u4ef6\u3002",ordinary=True)
        turn(a,interrupted,"\u660e\u5929",ordinary=True)
        session_pending=conv(a)
        turn(a,session_pending,"\u67e5\u8be2\u7a7a\u6559\u5ba4",parses=True)
        ordinary_cid=conv(a)
        frames,_=turn(a,ordinary_cid,"\u660e\u5929\u8981\u53bb\u56fe\u4e66\u9986\u3002",ordinary=True)
        reply_id=next(x["message_id"] for x in frames if isinstance(x,dict) and "message_id" in x)
        turn(a,ordinary_cid,"",ordinary=True,retry=reply_id)
        expect(a.post("/api/auth/logout",json={}),200)
        deny(a,{"conversation_id":owned_cid,"message":"\u6539\u6210\u540e\u5929"},401)
        sign_in(a,"fixture-mfa",mfa=True)
        turn(a,session_pending,"\u660e\u5929",ordinary=True)
        print(json.dumps({"status":"PASS","gatewayIsolation":"synthetic TLS and disposable PostgreSQL",
              "ordinaryNoDateParse":True,"classroomNoModel":True,"exactNonconsecutiveDates":True,
              "ambiguousNoSchoolHandler":True,"ownershipAndStaleLogin":True,"ordinaryRetryNoDateParse":True,
              "realServicesCalled":False}))


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root",type=Path,default=ROOT)
    ap.add_argument("--postgres-kit",type=Path,required=True)
    ap.add_argument("--mode-flag",action="append",default=[])
    ap.add_argument("--date-event",default="classroom_date_binding")
    ap.add_argument("--handler-event",default="campus_parameter_handler")
    ap.add_argument("--model-event",default="classroom_parameter_request")
    ap.add_argument("--direct",action="store_true")
    args=ap.parse_args()
    run(args.root.resolve(strict=True),args.postgres_kit.resolve(strict=True),
        args.mode_flag,args.date_event,args.handler_event,args.model_event,args.direct)
