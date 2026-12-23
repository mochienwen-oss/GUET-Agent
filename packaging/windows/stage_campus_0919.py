"""Stage an independent local 0.9.19 release atop the validated portable 0.9.18 carrier."""
from argparse import ArgumentParser
from datetime import datetime,timezone
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from stage_campus_0918 import regular,digest,copytree,copy_bytes

VERSION="0.9.19"
VARIANT="campus-rag-0919-local"
SOURCE=Path(__file__).resolve().parents[2]
RELEASE=Path("D:/guet-agent-campus-mfa/release")
BASE=RELEASE/"0.9.18/Campus-RAG-Windows"
DEST=RELEASE/f"{VERSION}/Campus-RAG-Windows"
BACKEND=[
    "backend/conversations/campus_router.py","backend/conversations/public_campus.py",
    "backend/conversations/desktop_context.py","backend/conversations/routes.py",
    "backend/knowledge/regulations/dashscope_sai.py","backend/knowledge/regulations/public_history.py",
    "backend/knowledge/regulations/policy_values.py","backend/llm/dashscope_live.py",
    "scripts/evaluation/verify_native_policy_application.cjs",
]
EXE="GUET-Campus-Gate-096.exe"

def stage(asar,rendered):
    for item in (SOURCE,RELEASE,BASE,asar,rendered):
        regular(item)
    if DEST.exists() or DEST.parent.exists() or shutil.disk_usage(RELEASE).free<8_000_000_000:
        raise ValueError("fresh independent release path or disk required")
    base=json.loads((BASE/"win-unpacked/resources/BUILD-INFO.json").read_text(encoding="utf-8"))
    assert base["version"]=="0.9.18" and base["delivery"]=="portable"
    assert digest(BASE/"win-unpacked"/EXE)==base["exe_sha256"]
    assert digest(BASE/"win-unpacked/resources/app.asar")==base["app_asar_sha256"]
    DEST.mkdir(parents=True)
    copytree(BASE/"win-unpacked",DEST/"win-unpacked",lambda path,names:
        {"app.asar","renderer","BUILD-INFO.json"} & set(names) if path==Path("resources") else set())
    resources=DEST/"win-unpacked/resources"
    copytree(rendered,resources/"renderer")
    print("0.9.19 independent renderer staged",flush=True)
    copytree(BASE/"runtime",DEST/"runtime")
    assert digest(DEST/"win-unpacked"/EXE)==base["exe_sha256"]
    assert digest(DEST/"runtime/regulations/regulations.snapshot")==base["regulations_snapshot_sha256"]
    service=DEST/"runtime/service"
    for rel in BACKEND:
        copy_bytes(SOURCE/rel,service/rel)
    entry=service/"scripts/runtime/start-campus-full.py"
    old=entry.read_text(encoding="utf-8")
    assert 'stamp.get("version")!="0.9.18"' in old
    entry.write_text(old.replace("0.9.18",VERSION).replace("0918","0919"),encoding="utf-8",newline="\n")
    print("0.9.19 independent backend staged",flush=True)
    with TemporaryDirectory(prefix="guet-0919-asar-") as work:
        root=Path(work)
        subprocess.run(["node",str(asar),"extract",str(BASE/"win-unpacked/resources/app.asar"),str(root)],check=True)
        pkg=root/"package.json"
        data=json.loads(pkg.read_text(encoding="utf-8"))
        assert data["version"]=="0.9.18"
        data["version"]=VERSION
        pkg.write_text(json.dumps(data),encoding="utf-8")
        copy_bytes(SOURCE/"desktop/src/full-chat.cjs",root/"src/full-chat.cjs")
        subprocess.run(["node","--check",str(root/"src/full-chat.cjs")],check=True)
        subprocess.run(["node",str(asar),"pack",str(root),str(resources/"app.asar")],check=True)
    stamp={**base,"version":VERSION,"variant":VARIANT,"baseline":"0.9.18",
           "built_at":datetime.now(timezone.utc).isoformat(),
           "app_asar_sha256":digest(resources/"app.asar"),
           "patch_sha256":{f:digest(service/f) for f in [*BACKEND,"scripts/runtime/start-campus-full.py"]},
           "renderer_sha256":{p.relative_to(resources/"renderer").as_posix():digest(p)
                              for p in (resources/"renderer").rglob("*") if p.is_file()}}
    for p in (DEST/"BUILD-INFO.json",resources/"BUILD-INFO.json"):
        p.write_text(json.dumps(stamp,indent=2)+"\n",encoding="utf-8")
    copy_bytes(BASE/"Start-Campus-0918.cmd",DEST/"Start-Campus-0919.cmd")
    assert digest(BASE/"win-unpacked/resources/app.asar")==base["app_asar_sha256"]
    print("STAGED_0919 no shortcut changed",flush=True)

if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--asar",type=Path,required=True)
    p.add_argument("--renderer",type=Path,required=True)
    o=p.parse_args()
    stage(o.asar.resolve(strict=True),o.renderer.resolve(strict=True))
