"""Build a local Windows portable package that contains no copies of BGE models."""
from argparse import ArgumentParser
from datetime import datetime,timezone
from hashlib import file_digest
import json
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory

SOURCE=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(SOURCE/"scripts/runtime"))
from shared_regulations_models import RELEASE_MODEL_DIRS,stamp,verified_models

RELEASE=Path(r"D:\guet-agent-campus-mfa\release")
EXE="GUET-Campus-Gate-096.exe"
PATCH=[
    "backend/core/config.py","backend/knowledge/regulations/related.py",
    "scripts/runtime/shared_regulations_models.py","scripts/runtime/campus_full_local.py",
]
_ARTIFACT={"regulations.snapshot","regulations.vectors.bin"}
_MODEL_OR_WEIGHT=re.compile(r"(?i)(?:\.safetensors|pytorch_model(?:[.-]|$)|\.onnx(?:[_\.]data)?$|^bge-m3$|^rerank-m3$)")


def regular(p):
    info=p.stat(follow_symlinks=False)
    if p.is_symlink() or getattr(info,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",1024):
        raise ValueError("release contains reparse path")
    return p


def digest(p):
    with regular(p).open("rb") as stream:
        return file_digest(stream,"sha256").hexdigest()


def copied_tree(src,dst,exclude):
    regular(src)
    def ignored(directory,names):
        rel=Path(directory).relative_to(src)
        skip=set(exclude(rel,names))|set(shutil.ignore_patterns("__pycache__","*.pyc","*.pyo")(directory,names))
        for name in set(names)-skip:
            regular(Path(directory)/name)
        return skip
    shutil.copytree(src,dst,ignore=ignored)


def skip_runtime(directory,names):
    if directory==Path("regulations"):
        return set(names)-_ARTIFACT
    return set()


def assert_model_free(release):
    assets=release/"runtime/regulations"
    if {p.name for p in assets.iterdir()}!=_ARTIFACT:
        raise ValueError("unexpected regulations package content")
    # The installed dependency contains three tiny ONNX test fixtures, not BGE.
    dependency_fixtures={f"runtime/python/Lib/site-packages/onnxruntime/datasets/{name}" for name in
                         ("logreg_iris.onnx","mul_1.onnx","sigmoid.onnx")}
    for path in release.rglob("*"):
        if (_MODEL_OR_WEIGHT.search(path.name) and
                not (path.relative_to(release).as_posix() in dependency_fixtures and path.stat().st_size<100_000)):
            raise ValueError("model weights unexpectedly included")


def version_ok(value):
    return re.fullmatch(r"0\.9\.[1-9]\d{0,3}",value) is not None


def stage(asar,base_version,version,*,destination_root=None):
    if not version_ok(base_version) or not version_ok(version) or int(version.rsplit(".",1)[-1]) <= int(base_version.rsplit(".",1)[-1]):
        raise ValueError("expected a new local release version")
    tag=version.replace(".","")
    base=RELEASE/base_version/"Campus-RAG-Windows"
    dest=(destination_root or RELEASE)/version/"Campus-RAG-Windows"
    for p in (SOURCE,RELEASE,base,asar):
        regular(p)
        if p.resolve(strict=True)!=p:
            raise ValueError("release path is not canonical")
    if dest.parent.exists() or shutil.disk_usage(RELEASE).free<3_000_000_000:
        raise ValueError("a fresh local release path and 3 GB of free space are required")
    base_res=base/"win-unpacked/resources"
    metadata=json.loads((base_res/"BUILD-INFO.json").read_text(encoding="utf8"))
    if metadata["version"]!=base_version or metadata["delivery"]!="portable":
        raise ValueError("carrier mismatch")
    if (digest(base_res/"app.asar")!=metadata["app_asar_sha256"] or
            digest(base/"win-unpacked"/EXE)!=metadata["exe_sha256"]):
        raise ValueError("carrier fingerprint mismatch")
    verified_models()
    print("SHARED_BGE_PINNED before copy",flush=True)
    dest.mkdir(parents=True)
    copied_tree(base/"win-unpacked",dest/"win-unpacked",
        lambda path,names: {"app.asar","BUILD-INFO.json"} & set(names) if path==Path("resources") else set())
    assets=dest/"win-unpacked/resources"
    copied_tree(base/"runtime",dest/"runtime",skip_runtime)
    assert_model_free(dest)
    print("SHARED_BGE_WEIGHTS_OMITTED",flush=True)
    service=dest/"runtime/service"
    for relative in PATCH:
        shutil.copy2(regular(SOURCE/relative),service/relative)
    entry=service/"scripts/runtime/start-campus-full.py"
    template=(SOURCE/"scripts/runtime/start-campus-full.py").read_text(encoding="utf8")
    if ('stamp.get("version")!="0.9.18"' not in template or "_REQUIRE_SHARED_MODELS = False" not in template):
        raise ValueError("unrecognized launcher template")
    entry.write_text(template.replace("_REQUIRE_SHARED_MODELS = False","_REQUIRE_SHARED_MODELS = True")
                     .replace("0.9.18",version).replace("0918",tag),encoding="utf8",newline="\n")
    if digest(dest/"runtime/regulations/regulations.snapshot")!=metadata["regulations_snapshot_sha256"]:
        raise ValueError("regulations snapshot fingerprint mismatch")
    with TemporaryDirectory(prefix="guet-shared-asar-") as tmp:
        root=Path(tmp)
        subprocess.run(["node",str(asar),"extract",str(base_res/"app.asar"),str(root)],check=True)
        package=root/"package.json"
        info=json.loads(package.read_text(encoding="utf8"))
        if info["version"]!=base_version:
            raise ValueError("native renderer version mismatch")
        info["version"]=version
        package.write_text(json.dumps(info),encoding="utf8")
        subprocess.run(["node",str(asar),"pack",str(root),str(assets/"app.asar")],check=True)
    metadata.pop("local_model_sha256",None)
    newest={**metadata,"version":version,"variant":"campus-rag-"+tag+"-local","baseline":base_version,
            "regulations_models":stamp(),"built_at":datetime.now(timezone.utc).isoformat(),
            "app_asar_sha256":digest(assets/"app.asar"),
            "patch_sha256":{**metadata.get("patch_sha256",{}),
                            **{item:digest(service/item) for item in [*PATCH,"scripts/runtime/start-campus-full.py"]}}}
    for p in (dest/"BUILD-INFO.json",assets/"BUILD-INFO.json"):
        p.write_text(json.dumps(newest,indent=2)+"\n",encoding="utf8")
    assert_model_free(dest)
    shutil.copy2(regular(base/f"Start-Campus-{base_version.replace('.','')}.cmd"),dest/f"Start-Campus-{tag}.cmd")
    print(f"MODEL_FREE_CANDIDATE {version} no shortcuts changed",flush=True)

if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--asar",type=Path,required=True)
    p.add_argument("--base-version",default="0.9.19")
    p.add_argument("--version",default="0.9.20")
    args=p.parse_args()
    stage(args.asar.resolve(strict=True),args.base_version,args.version)
