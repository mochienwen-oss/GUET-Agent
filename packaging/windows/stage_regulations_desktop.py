"""Stage local-only regulation assets and read-only source into a built 0.9.7 package."""
from argparse import ArgumentParser
from hashlib import file_digest
import io
import json
from pathlib import Path
import re
from shutil import copy2, copytree, ignore_patterns
import stat
import subprocess
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
MODEL_FILES = ("config.json", "sentence_bert_config.json", "1_Pooling/config.json", "tokenizer.json",
               "tokenizer_config.json", "special_tokens_map.json", "sentencepiece.bpe.model", "pytorch_model.bin")
ARTIFACTS = {
    "regulations.snapshot": "e725f784eaeb55dad59b38d988186676d7c034d90b0987d303750891b729f753",
    "regulations.vectors.bin": "4d213f1f510b1395ff9042269a0e5313892f79f9c6e31946e9d07bffc5bb484c",
    "pytorch_model.bin": "b5e0ce3470abf5ef3831aa1bd5553b486803e83251590ab7ff35a117cf6aad38",
}


def valid(p, directory=False):
    if (not p.is_absolute() or p.resolve(strict=True) != p or
        (p.stat(follow_symlinks=False).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT) or
        (not p.is_dir() if directory else not p.is_file())):
        raise ValueError("expected a regular local path")
    return p


def check_digest(path, expected):
    with valid(path).open("rb") as f:
        if file_digest(f, "sha256").hexdigest() != expected:
            raise ValueError("release artifact fingerprint mismatch")


def copy_frozen_dir(source, target):
    def ignore(directory, entries):
        for name in entries:
            q = Path(directory)/name
            valid(q, q.is_dir())
        return ignore_patterns("__pycache__", "*.pyc", "*.pyo")(directory, entries)
    copytree(valid(source, True), target, ignore=ignore)


def main():
    opts = ArgumentParser(description=__doc__)
    for key in ("package", "base-package", "snapshot", "vectors", "model", "dependencies"):
        opts.add_argument("--" + key, required=True, type=Path)
    args = opts.parse_args()
    out = valid(args.package, True)
    build = json.loads((out/"win-unpacked/resources/BUILD-INFO.json").read_text(encoding="utf-8"))
    commit = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    if build["version"] != "0.9.7" or build["variant"] != "campus-rag-097-local" or build["commit"] != commit:
        raise ValueError("renderer and service must be built from the same commit")
    base = valid(args.base_package, True)
    base_stamp = json.loads((base/"win-unpacked/resources/BUILD-INFO.json").read_text(encoding="utf-8"))
    if base_stamp["version"] != "0.9.6" or base_stamp["commit"] != "1262f3ffc84546029c3b5be468b9c2856f33434b":
        raise ValueError("unknown base runtime")
    if not (base/"runtime/python/python.exe").is_file() or not (base/"runtime/pgsql/bin/pg_ctl.exe").is_file():
        raise ValueError("incomplete portable base")
    for path, name in ((args.snapshot,"regulations.snapshot"),(args.vectors,"regulations.vectors.bin"),
                       (args.model/"pytorch_model.bin","pytorch_model.bin")):
        check_digest(path,ARTIFACTS[name])
    model = valid(args.model, True)
    for name in MODEL_FILES:
        valid(model/name)
    dependencies = valid(args.dependencies, True)
    for name in ("torch","transformers","sentencepiece","numpy"):
        valid(dependencies/name, True)

    runtime = out/"runtime"
    runtime.mkdir()
    assets = runtime/"regulations"
    assets.mkdir()
    copy2(args.snapshot,assets/"regulations.snapshot")
    copy2(args.vectors,assets/"regulations.vectors.bin")
    for name in MODEL_FILES:
        target = assets/"bge-m3"/name
        target.parent.mkdir(parents=True,exist_ok=True)
        copy2(model/name,target)
    copy_frozen_dir(base/"runtime/python",runtime/"python")
    copy_frozen_dir(base/"runtime/pgsql",runtime/"pgsql")
    copy_frozen_dir(dependencies,runtime/"rag-deps")

    # Use only committed paths, never the developer checkout or live old runtime data.
    files = subprocess.check_output(["git","-C",str(ROOT),"archive","--format=zip",commit,
                                    "backend","scripts/runtime","deploy/llm-api.json","requirements.txt"])
    with ZipFile(io.BytesIO(files)) as archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            name = info.filename
            if (any(part in {".env","school_sessions","chat_files","course_tables","__pycache__"} for part in name.split("/"))
                    or name.endswith((".db", ".sqlite", ".sqlite3", ".log", ".pfx", ".key")) or
                    (name.endswith(".pem") and name != "backend/llm/resources/certifi-2026.11.20.pem")):
                raise ValueError("unexpected private runtime input")
            target = runtime/"service"/name
            if not target.resolve().is_relative_to(runtime/"service"):
                raise ValueError("unsafe release entry")
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(archive.read(name))
    config = (runtime/"service/deploy/llm-api.json").read_text(encoding="utf-8")
    if re.search(r"\bsk-[A-Za-z0-9_-]{16,}",config):
        raise ValueError("live credentials must not be bundled")
    copy2(ROOT/"packaging/windows/Start-Campus-097.cmd",out/"Start-Campus-097.cmd")
    copy2(ROOT/"packaging/windows/README-0.9.7.md",out/"README-0.9.7.md")
    print("GUET_WINDOWS_RUNTIME_STAGED",out)


if __name__ == "__main__":
    main()
