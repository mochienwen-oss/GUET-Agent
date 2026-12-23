"""Build a separate local 0.9.18 portable candidate from the vetted 0.9.17 carrier.

Renderer is built separately with installed frontend dependencies; ASAR uses the
already installed Electron tool. This script never installs or changes shortcuts.
"""
from argparse import ArgumentParser
from datetime import datetime,timezone
from hashlib import file_digest
import json
from pathlib import Path
import re
import shutil
import stat
import subprocess
from tempfile import TemporaryDirectory

SOURCE=Path(__file__).resolve().parents[2]
RELEASE=Path("D:/guet-agent-campus-mfa/release")
BASE=RELEASE/"0.9.17/Campus-RAG-Windows"
DEST=RELEASE/"0.9.18/Campus-RAG-Windows"
MODEL=SOURCE/"model/rerank_m3"
WEIGHTS=("config.json","model.safetensors","tokenizer.json","tokenizer_config.json",
         "special_tokens_map.json","sentencepiece.bpe.model")


def regular(p):
    if p.resolve(strict=True)!=p or p.stat(follow_symlinks=False).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Release input isn't regular: {p.name}")


def digest(p):
    with p.open("rb") as f:
        return file_digest(f,"sha256").hexdigest()


def ignore(directory,names):
    return set(shutil.ignore_patterns("__pycache__","*.pyc","*.pyo")(directory,names))


def copy_bytes(src,dst):
    src=Path(src)
    regular(src)
    return shutil.copy2(src,dst)


def copytree(src,dst,exclude=None):
    regular(src)
    def filtering(directory,names):
        skip=ignore(directory,names)
        if exclude:
            skip.update(exclude(Path(directory).relative_to(src),names))
        for name in set(names)-skip:
            regular(Path(directory)/name)
        return skip
    shutil.copytree(src,dst,copy_function=copy_bytes,ignore=filtering,dirs_exist_ok=False)


def stage(asar,rendered):
    for p in (SOURCE,BASE,RELEASE,asar,rendered):
        regular(p)
    if DEST.exists() or DEST.parent.exists():
        raise ValueError("0.9.18 path is not fresh")
    if shutil.disk_usage(RELEASE).free<8_000_000_000:
        raise ValueError("insufficient local disk for a separate release")
    baseline=json.loads((BASE/"win-unpacked/resources/BUILD-INFO.json").read_text(encoding="utf8"))
    assert baseline["version"]=="0.9.17" and baseline["delivery"]=="portable"
    DEST.mkdir(parents=True)
    print("staging native carrier",flush=True)
    copytree(BASE/"win-unpacked",DEST/"win-unpacked",lambda parent,names:
             {"app.asar","renderer","BUILD-INFO.json"}&set(names) if parent==Path("resources") else set())
    resources=DEST/"win-unpacked/resources"
    assert (rendered/"desktop.html").is_file()
    copytree(rendered,resources/"renderer")
    exe="GUET-Campus-Gate-096.exe"
    assert digest(DEST/"win-unpacked"/exe)==digest(BASE/"win-unpacked"/exe)
    print("staging read-only Python, PostgreSQL and retrieval",flush=True)
    copytree(BASE/"runtime",DEST/"runtime",lambda parent,names:
             {"service"}&set(names) if parent==Path(".") else {"rerank-m3"}&set(names) if parent==Path("regulations") else set())
    service=DEST/"runtime/service"
    original=BASE/"runtime/service"
    copytree(original,service)
    print("staging verified local reranker",flush=True)
    rerank=DEST/"runtime/regulations/rerank-m3"
    rerank.mkdir()
    model_manifest={}
    for f in WEIGHTS:
        copy_bytes(MODEL/f,rerank/f)
        model_manifest[f]=digest(MODEL/f)
        assert model_manifest[f]==digest(rerank/f)
    from_public=DEST/"runtime/regulations/regulations.snapshot"
    assert digest(from_public)=="e725f784eaeb55dad59b38d988186676d7c034d90b0987d303750891b729f753"
    code_manifest={}
    def overlay(relative):
        b=SOURCE/relative
        assert b.is_file()
        target=service/relative
        target.parent.mkdir(parents=True,exist_ok=True)
        copy_bytes(b,target)
        code_manifest[relative]=digest(b)
    snap=subprocess.check_output(["git","ls-files","-m","-o","--exclude-standard","-z","--","backend"],cwd=SOURCE)
    for f in sorted(set(snap.decode("utf8").split("\x00"))-{""}):
        rel=Path(f)
        assert rel.parts[0]=="backend" and ".." not in rel.parts
        if rel.suffix==".py" or (rel.suffix==".txt" and rel.parts[:3]==("backend","agent","prompts")):
            assert "data" not in rel.parts
            overlay(f)
    for f in ("scripts/runtime/start-campus-full.py","scripts/runtime/campus_full_local.py",
              "scripts/evaluation/verify_native_policy_application.cjs"):
        overlay(f)
    cfg=(service/"deploy/llm-api.json").read_text(encoding="utf8")
    assert not re.search(r"\bsk-[A-Za-z0-9_-]{16,}|authorization\W+bearer",cfg,re.I)
    assert 'RELATED_PARENT_POOL = 8' in (service/"backend/knowledge/regulations/desktop_turn.py").read_text("utf8")
    assert "APPROVED_SNAPSHOT =" in (service/"backend/knowledge/regulations/dashscope_sai.py").read_text("utf8")
    # Use a new staging dir, never edit any file from the older carrier.
    with TemporaryDirectory(prefix="guet-0918-asar-") as work:
        root=Path(work)
        copytree(SOURCE/"desktop/src",root/"src")
        for f in (root/"src").glob("*.cjs"):
            code_manifest["desktop/src/"+f.name]=digest(f)
            subprocess.run(["node","--check",str(f)],check=True)
        (root/"package.json").write_text(json.dumps({"name":"guet-campus-ui","productName":"GUET-Campus-Gate-096",
                    "version":"0.9.18","private":True,"main":"src/main.cjs"})+"\n",encoding="utf8")
        subprocess.run(["node",str(asar),"pack",str(root),str(resources/"app.asar")],check=True)
        subprocess.run(["node",str(asar),"list",str(resources/"app.asar")],check=True)
    stamp={"version":"0.9.18","variant":"campus-rag-0918-local","signed":False,
           "architecture":"x64","loopback_only":True,"delivery":"portable",
           "baseline":"0.9.17","native_executable_name":exe,"built_at":datetime.now(timezone.utc).isoformat(),
           "patch_sha256":code_manifest,"local_model_sha256":model_manifest,"regulations_snapshot_sha256":digest(from_public),
           "renderer_sha256":{p.relative_to(resources/"renderer").as_posix():digest(p)
                              for p in sorted((resources/"renderer").rglob("*")) if p.is_file()},
           "app_asar_sha256":digest(resources/"app.asar"),"exe_sha256":digest(DEST/"win-unpacked"/exe)}
    for path in (DEST/"BUILD-INFO.json",resources/"BUILD-INFO.json"):
        path.write_text(json.dumps(stamp,indent=2)+"\n",encoding="utf8")
    old=(BASE/"Start-Campus-0917.cmd").read_bytes()
    (DEST/"Start-Campus-0918.cmd").write_bytes(old)
    print("STAGED 0.9.18; renderer and formal verification pending",flush=True)


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--asar-cli",type=Path,required=True)
    p.add_argument("--renderer",type=Path,required=True)
    args=p.parse_args()
    stage(args.asar_cli.resolve(strict=True),args.renderer.resolve(strict=True))
