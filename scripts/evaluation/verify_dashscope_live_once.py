"""Opt-in one real live-transport check with fake school data, never a deployment."""
from argparse import ArgumentParser
from contextlib import ExitStack
import importlib.util
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory

import httpx

from verify_campus_full_local import sign_in, make, rows, events


def module_at(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def check(package, receipt):
    service = package / "runtime" / "service"
    launcher = module_at("local_launcher", service / "scripts/runtime/start-campus-full.py")
    sys.path.insert(0, str(service / "backend"))
    from llm.dashscope_connection import ENV_KEY, KEY_FILE, MODEL, read_key
    from llm.dashscope_live import CHECK_QUESTION

    # Do not rerun this operation for an interrupted or unacknowledged attempt.
    with receipt.open("x",encoding="utf-8") as f:
        json.dump({"status":"reserved","providerCalls":0},f)
    result={"status":"incomplete","providerCalls":0}
    process = None
    try:
        env = {k:v for k,v in os.environ.items() if k.upper() in {
            "SYSTEMROOT","WINDIR","SYSTEMDRIVE","TEMP","TMP","PATH"}}
        env[ENV_KEY] = read_key(service/"deploy/llm-api.json", os.environ.pop(ENV_KEY,None), KEY_FILE)
        with TemporaryDirectory(prefix="guet-092-live-check-") as d, ExitStack() as stack:
            owned = Path(d)/"db"
            launcher.private_folder(owned)
            config = stack.enter_context(launcher.database(package,owned))
            runner = service/"scripts/runtime/campus_full_local.py"
            process = subprocess.Popen([sys.executable,"-I","-B",str(runner),"--pg-config",str(config),
                                        "--synthetic-test","--dashscope-live-check",
                                        "--parent-pid",str(os.getpid()),"--minutes","2"],
                                       cwd=service,env=env,stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                                       creationflags=launcher._NO_WINDOW, text=True)
            def stop():
                if process.poll() is None:
                    process.terminate()
                    process.wait(timeout=10)
            stack.callback(stop)
            env.pop(ENV_KEY)
            item=json.loads(process.stdout.readline())
            assert item["kind"]=="ready" and item["mode"]=="synthetic-school"
            assert item["origin"].startswith("https://127.0.0.1:")
            cert=Path(item["ca_cert"]).resolve(strict=True)
            assert cert.name=="ca.pem" and cert.parent.name.startswith("guet-full-desktop-synthetic-")
            tls=ssl.create_default_context(cafile=str(cert))
            c=stack.enter_context(httpx.Client(base_url=item["origin"],verify=tls,trust_env=False,timeout=55))
            health=c.get("/api/desktop/health").json()
            assert health["model_live"] is True and health["model_provider"]=="dashscope" and not health["rag"]
            assert c.post("/api/chat",json={"message":CHECK_QUESTION}).status_code==401
            sign_in(c,"fixture-mfa",mfa=True)
            cid=make(c,"Synthetic model check")
            body={"conversation_id":cid,"message":CHECK_QUESTION}
            assert c.post("/api/chat",json=body).status_code==403
            assert rows(c,cid)==[]
            result["providerCalls"]=1
            # The only attempt. No automatic retry or alternate provider even on a metered failure.
            with c.stream("POST","/api/chat",json={**body,"outbound_consent":True}) as response:
                assert response.status_code==200
                frames=list(events(response))
            result["provider"]=json.loads(process.stdout.readline())
            if result["provider"].get("outcome")=="ok":
                assert frames[-1]=="DONE" and all(not (isinstance(x,dict) and "error" in x) for x in frames)
                assert result["provider"]["returned_model"]==MODEL and result["provider"]["http_status"]==200
                saved=rows(c,cid)
                assert len(saved)==2 and saved[0]["content"]==CHECK_QUESTION and saved[1]["content"].strip()
                result.update(status="PASS",original_sse=True,stored=True)
            else:
                result["status"]="provider_failed"
    finally:
        receipt.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        print(json.dumps(result,ensure_ascii=False))


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--package",type=Path,required=True)
    p.add_argument("--receipt",type=Path,required=True)
    p.add_argument("--authorize-one-synthetic-question",action="store_true",required=True)
    a=p.parse_args()
    check(a.package.resolve(strict=True), a.receipt.resolve())
