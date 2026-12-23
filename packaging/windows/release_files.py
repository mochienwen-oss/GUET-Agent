"""Copy installed license notices and export a clean Git-backed source archive."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tempfile
import zipfile


def dependency_licenses(root: Path, dest: Path) -> None:
    def copy(source: Path, target: Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)

    def notices(path: Path) -> list[Path]:
        return [f for f in path.iterdir() if f.is_file() and f.name.lower().startswith(("license", "licence", "notice", "copying", "copyright"))]

    front = root / "frontend/node_modules"
    for manifest in sorted(front.glob("**/package.json")):
        path = manifest.parent
        if path.parent.name != "node_modules" and not path.parent.name.startswith("@"):
            continue
        relative = path.relative_to(front)
        for file in notices(path):
            copy(file, dest / "npm-frontend" / relative / file.name)


PRIVATE_PARTS = {
    ".git", ".venv", "node_modules", "school_sessions", "chat_files", "course_tables",
    "document_assets", "tool_results", "dist-desktop", "release", ".stage", "__pycache__",
}
PRIVATE_EXT = {".pem", ".key", ".p12", ".pfx", ".sqlite", ".sqlite3", ".db", ".log"}
PUBLIC_CA_PATH = "backend/llm/resources/certifi-2026.11.20.pem"
PUBLIC_CA_SHA256 = "bb92c6ac31c92f4f553bffd6bf093db02c858c23e111b0b4df9bafa3fdbe00d1"


def source(root: Path, dest: Path, version: str, commit: str, tree: str) -> None:
    name = f"GUET-Campus-Validated-{version}-source.zip"
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        existing = Path(tmp) / "tree.zip"
        candidate = Path(tmp) / "source.zip"
        subprocess.run(["git", "-C", str(root), "archive", "--format=zip", "-o", str(existing), commit], check=True)
        omitted = []
        with zipfile.ZipFile(existing) as src, zipfile.ZipFile(candidate, "w", compression=zipfile.ZIP_DEFLATED) as out:
            for entry in src.infolist():
                p = PurePosixPath(entry.filename)
                if p.parts and p.parts[0] == "model":
                    omitted.append(entry.filename)
                    continue
                public_ca = p.as_posix() == PUBLIC_CA_PATH
                if public_ca and sha256(src.read(entry)).hexdigest() != PUBLIC_CA_SHA256:
                    raise RuntimeError("Public root CA bundle failed the upstream checksum")
                if (set(p.parts) & PRIVATE_PARTS or (p.suffix.lower() in PRIVATE_EXT and not public_ca)
                        or (p.name.startswith(".env") and not p.name.endswith(".example"))
                        or p.name == "SOURCE-METADATA.json"):
                    raise RuntimeError(f"Do not distribute protected path {p}")
                if entry.is_dir():
                    out.writestr(entry, b"")
                else:
                    with src.open(entry) as inp, out.open(entry, "w") as output:
                        shutil.copyfileobj(inp, output)
            out.writestr("SOURCE-METADATA.json", json.dumps({
                "version": version, "commit": commit, "tree": tree,
                "excluded": omitted,
            }, indent=2) + "\n")
        required = {"README.md", "BUILDING.md", "desktop/src/campus-client.cjs", "desktop/src/campus-services.cjs", "desktop/package-lock.json",
                    "frontend/package-lock.json", "frontend/src/features/campus-desktop/runtime.ts", "scripts/build/build-windows.ps1",
                    "frontend/src/features/campus-desktop/CampusSchedulePage.vue", "frontend/src/features/campus-desktop/ComposerLightHandoff.vue", "frontend/src/features/campus-desktop/ComposerRefractionHandoff.vue", "frontend/src/features/campus-desktop/CampusServices.vue", "frontend/src/features/campus-desktop/CampusNotificationBell.vue",
                    "backend/application/campus_parity.py", "backend/application/campus_desktop_profile.py",
                    "backend/application/campus_mail_preview.py", "backend/application/campus_desktop_auth.py", "backend/application/campus_chat_tool.py", "backend/application/_campus_smtp_capture.py",
                    "scripts/runtime/campus_real_local.py", "scripts/runtime/start-campus-real.ps1", "backend/application/campus_real_local.py",
                    "desktop/src/full-chat.cjs", "backend/application/desktop_full.py", "scripts/runtime/campus_full_local.py",
                    PUBLIC_CA_PATH, "backend/llm/resources/certifi-2026.11.20-LICENSE.txt",
                    "backend/llm/dashscope_probe.py", "scripts/evaluation/verify_dashscope_windows.cjs",
                    "backend/llm/campus_prompt.py", "backend/llm/dashscope_connection.py", "backend/llm/dashscope_live.py",
                    "scripts/evaluation/verify_dashscope_live.py",
                    "packaging/windows/Start-CampusValidated-093.cmd",
                    "backend/campus/classroom_parameters.py", "backend/campus/course_parameters.py",
                    "backend/agent/orchestration/campus_slot_provider.py",
                    "scripts/evaluation/verify_campus_parameters_local.py",
                    "packaging/requirements-campus-local.txt", "backend/knowledge/fixtures/campus_catalog.synthetic.json"}
        with zipfile.ZipFile(candidate) as validated:
            if required - set(validated.namelist()) or validated.testzip() is not None:
                raise RuntimeError("source archive is incomplete")
        candidate.replace(dest / name)


def main() -> None:
    p = argparse.ArgumentParser()
    cmds = p.add_subparsers(dest="command", required=True)
    for cmd in ("licenses", "source"):
        sub = cmds.add_parser(cmd)
        sub.add_argument("root", type=Path)
        sub.add_argument("dest", type=Path)
        if cmd == "source":
            for arg in ("version", "commit", "tree"):
                sub.add_argument(arg)
    a = p.parse_args()
    if a.command == "licenses":
        dependency_licenses(a.root, a.dest)
    else:
        source(a.root, a.dest, a.version, a.commit, a.tree)


if __name__ == "__main__":
    main()
