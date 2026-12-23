"""Verify a model-free package by running real local retrieval with synthetic school state."""
from argparse import ArgumentParser
from importlib.util import module_from_spec,spec_from_file_location
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.request import HTTPSHandler,ProxyHandler,Request,build_opener

def check(package):
    assets=package/"runtime/regulations"
    if {p.name for p in assets.iterdir()}!={"regulations.snapshot","regulations.vectors.bin"}:
        raise ValueError("package unexpectedly has embedded models")
    runtime=package/"runtime/service/scripts/runtime"
    sys.path.insert(0,str(runtime))
    from shared_regulations_models import stamp
    proof=json.loads((package/"BUILD-INFO.json").read_text(encoding="utf8"))
    assert proof["regulations_models"]==stamp()
    module_file=runtime/"start-campus-full.py"
    spec=spec_from_file_location("package_launcher",module_file)
    launcher=module_from_spec(spec)
    spec.loader.exec_module(launcher)
    env={k:v for k,v in os.environ.items() if k.upper() in {
        "SYSTEMROOT","WINDIR","SYSTEMDRIVE","TEMP","TMP","PATH","COMSPEC","PATHEXT","PROGRAMDATA",
        "APPDATA","LOCALAPPDATA","USERPROFILE","USERNAME","HOMEDRIVE","HOMEPATH","PROCESSOR_ARCHITECTURE"}}
    with TemporaryDirectory(prefix="guet-public-shared-e2e-") as temp:
        state=Path(temp)/"database-state"
        launcher.private_folder(state)
        with launcher.database(package,state) as cfg:
            proc=subprocess.Popen([sys.executable,"-I","-B",str(runtime/"campus_full_local.py"),
                "--pg-config",str(cfg),"--regulations-assets",str(assets),
                "--deps",str(package/"runtime/rag-deps"),"--parent-pid",str(os.getpid()),
                "--synthetic-test","--shared-regulation-models"],cwd=runtime.parents[1],env=env,
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=launcher._NO_WINDOW,text=True)
            try:
                origin,ca=launcher.ready_application(proc,True)
                http=build_opener(ProxyHandler({}),HTTPSHandler(context=ssl.create_default_context(cafile=str(ca))))
                q="学生借教室开班会，该找哪个部门审批？"
                body=json.dumps({"message":q}).encode()
                req=Request(origin+"/api/campus/guest-chat",data=body,method="POST",
                            headers={"Content-Type":"application/json","X-GUET-Guest-Composer":"v1"})
                with http.open(req,timeout=125) as r:
                    answer=json.load(r)
                cards=answer.get("regulation_cards",[])
                assert answer.get("regulations_status") in {"ok","partial"} and len(cards)==3
                assert cards[0]["rank_group"]=="primary"
                assert "教室使用管理办法" in cards[0]["title"] and "校团委" in cards[0]["text"]
                print("SHARED_MODELS_RETRIEVAL_OK offline=true model_files_in_package=0 cards=3",flush=True)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(15)

if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--package",type=Path,required=True)
    check(p.parse_args().package.resolve(strict=True))
