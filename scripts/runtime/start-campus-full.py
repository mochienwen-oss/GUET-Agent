"""Start the portable desktop, its verified private PostgreSQL, and shared FastAPI."""
from argparse import ArgumentParser
from contextlib import contextmanager
import csv
import json
import os
from pathlib import Path
from queue import Queue
import re
from secrets import token_hex
import socket
import ssl
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import HTTPSHandler, ProxyHandler, Request, build_opener

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_NAME = "GUET-Campus-Gate-096"  # Stable app/data identity across package upgrades.
_REQUIRE_SHARED_MODELS = False  # Set by the model-free packaging stage.


def private_folder(folder):
    """Grant only this Windows identity and SYSTEM access to our new state."""
    if folder.exists():
        if not folder.is_dir() or folder.stat(follow_symlinks=False).st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise RuntimeError("desktop_state_invalid")
        return
    folder.mkdir()
    os_dir = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32"
    id_result = subprocess.run([str(os_dir / "whoami.exe"), "/user", "/fo", "csv", "/nh"],
                               check=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               creationflags=_NO_WINDOW, text=True)
    identities = [v for row in csv.reader(id_result.stdout.splitlines()) for v in row
                  if re.fullmatch(r"S-1-[0-9-]+", v)]
    if len(identities) != 1:
        raise RuntimeError("desktop_state_identity_unverified")
    subprocess.run([str(os_dir / "icacls.exe"), str(folder), "/inheritance:r", "/grant:r",
                    "*" + identities[0] + ":(OI)(CI)F", "*S-1-5-18:(OI)(CI)F"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   check=True, creationflags=_NO_WINDOW)


@contextmanager
def launch_lock(state):
    import msvcrt
    p = state / "launch.lock"
    if p.is_symlink():
        raise RuntimeError("desktop_launch_lock_invalid")
    with p.open("a+b") as stream:
        if stream.tell() == 0:
            stream.write(b"1")
            stream.flush()
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise RuntimeError("desktop_already_running") from None
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def write_config(path, config):
    if path.is_symlink():
        raise RuntimeError("desktop_database_config_invalid")
    tmp = path.with_name(path.name + "." + token_hex(5) + ".tmp")
    with tmp.open("x", encoding="utf-8") as f:
        json.dump(config, f)
    os.replace(tmp, path)


@contextmanager
def database(package, state):
    # Isolated (-I) Python intentionally excludes the entry script directory.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from campus_full_local import isolated_config
    import psycopg
    from psycopg import sql
    program = package / "runtime" / "pgsql" / "bin"
    data = state / "postgres"
    spec = state / "pg-config.json"
    log = state / "postgres.log"
    permission = stat.FILE_ATTRIBUTE_REPARSE_POINT
    if any(path.exists() and path.stat(follow_symlinks=False).st_file_attributes & permission for path in (data, spec, log)):
        raise RuntimeError("desktop_database_path_invalid")
    pg_ctl = program / "pg_ctl.exe"
    if not pg_ctl.is_file() or not (program / "postgres.exe").is_file():
        raise RuntimeError("bundled_postgresql_missing")
    top_env = {k:v for k,v in os.environ.items() if k.upper() in {"SYSTEMROOT","WINDIR","SYSTEMDRIVE","TEMP","TMP","PATH"}}

    def pg(args, *, ok=True):
        return subprocess.run([str(args[0]), *map(str,args[1:])], cwd=state, env=top_env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              creationflags=_NO_WINDOW, check=ok, timeout=48)

    if data.exists() != spec.exists():
        raise RuntimeError("desktop_database_pair_incomplete")
    fresh = not data.exists()
    cfg = isolated_config(spec) if not fresh else {
        "database":"guet_desktop_"+token_hex(6), "user":"guet_desk_"+token_hex(6),
        "password":token_hex(16), "nonce":token_hex(16)}
    cfg["port"] = port()
    if fresh:
        boot_user, boot_key = "guet_boot_"+token_hex(6), token_hex(16)
        password_file = state / "initial_password.txt"
        with password_file.open("x", encoding="ascii") as f:
            f.write(boot_key + "\n")
        try:
            pg([program/"initdb.exe", "-D", data, "-U", boot_user, "--auth=scram-sha-256",
                "--encoding=UTF8", "--locale=C", "--pwfile="+str(password_file)])
        finally:
            password_file.unlink(missing_ok=True)
    elif pg([pg_ctl,"status","-D",data],ok=False).returncode == 0:
        raise RuntimeError("desktop_database_already_running")
    started = False
    try:
        options = "-h 127.0.0.1 -p " + str(cfg["port"])
        pg([pg_ctl,"start","-D",data,"-l",log,"-o",options,"-w","-t","25"])
        started = True
        if fresh:
            params = {"host":"127.0.0.1","port":cfg["port"],"sslmode":"disable","connect_timeout":4}
            with psycopg.connect(**params, dbname="postgres", user=boot_user, password=boot_key,
                                 autocommit=True) as conn:
                who, db = sql.Identifier(cfg["user"]), sql.Identifier(cfg["database"])
                conn.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(who, sql.Literal(cfg["password"])))
                conn.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(db, who))
            with psycopg.connect(**params,dbname=cfg["database"],user=cfg["user"],password=cfg["password"]) as conn:
                conn.execute("CREATE TABLE desktop_runtime_stamp(nonce TEXT PRIMARY KEY)")
                conn.execute("INSERT INTO desktop_runtime_stamp VALUES (%s)", (cfg["nonce"],))
        write_config(spec,cfg)
        yield spec
    finally:
        if started:
            pg([pg_ctl,"stop","-D",data,"-m","fast","-w","-t","20"],ok=False)


def ready_application(backend, demo, *, sai_check=False):
    queue = Queue()
    Thread(target=lambda: queue.put(backend.stdout.readline()), daemon=True).start()
    item = json.loads(queue.get(timeout=50) or "{}")
    origin, cert = item.get("origin",""), Path(item.get("ca_cert",".")).resolve(strict=True)
    mode = "synthetic-school" if demo else "real-school"
    if item.get("kind")!="ready" or item.get("mode")!=mode or not re.fullmatch(
            r"https://127\.0\.0\.1:[1-9][0-9]{3,4}",origin):
        raise RuntimeError("full_local_service_not_ready")
    prefix = "guet-full-desktop-synthetic-" if demo else "guet-full-desktop-real-"
    if cert.name != "ca.pem" or not cert.parent.name.startswith(prefix):
        raise RuntimeError("local_ca_invalid")
    tls = ssl.create_default_context(cafile=str(cert))
    opener = build_opener(ProxyHandler({}), HTTPSHandler(context=tls))
    with opener.open(origin+"/api/desktop/health",timeout=5) as res:
        expected={"status":"ok","service":"guet-full-desktop-v1","mode":mode,
                  "rag":True,"school_auth":True,"schedule":True,"model":True}
        if not demo or sai_check:
            expected.update(dashscope_live=True, dashscope_direct_send=True,
                            model_live=True, model_provider="dashscope")
        if json.load(res)!=expected:
            raise RuntimeError("local_service_identity_mismatch")
    for method, path, status in (("GET","/api/conversations",401),("POST","/api/chat",401),
                                 ("POST","/api/campus/chat",404),("GET","/",404)):
        body=b'{"message":"anonymous readiness probe"}' if method=="POST" else None
        try:
            with opener.open(Request(origin+path,data=body,method=method,
                                     headers={"Content-Type":"application/json"}),timeout=5):
                raise RuntimeError("local_service_access_unexpected")
        except HTTPError as err:
            if err.code!=status:
                raise
    return origin, cert


def run(package, state, verify, *, demo=False, sai_check=False):
    exe = package / "win-unpacked" / (_NAME + ".exe")
    api = Path(__file__).resolve().with_name("campus_full_local.py")
    with (exe.parent / "resources" / "BUILD-INFO.json").open(encoding="utf-8") as file:
        stamp=json.load(file)
    if not exe.is_file() or stamp.get("version")!="0.9.18" or stamp.get("variant")!="campus-rag-0918-local":
        raise RuntimeError("desktop_package_version_mismatch")
    shared = stamp.get("regulations_models")
    if _REQUIRE_SHARED_MODELS or shared is not None:
        sys.path.insert(0, str(api.parent))  # -I deliberately excludes the entry directory.
        from shared_regulations_models import stamp as shared_model_stamp
        if shared != shared_model_stamp():
            raise RuntimeError("shared_model_manifest_mismatch")
    service_root = api.parents[2]
    sys.path.insert(0, str(service_root / "backend"))
    provider = {}
    if not demo or sai_check:
        from llm.dashscope_connection import ENV_KEY, KEY_FILE, read_key
        # Transfer no other private environment variables; the desktop never receives the key.
        provider[ENV_KEY] = read_key(service_root/"deploy/llm-api.json", os.environ.pop(ENV_KEY,None), KEY_FILE)
    with launch_lock(state), database(package,state) as spec:
        allowed = {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "TEMP", "TMP", "PATH", "COMSPEC",
                   "PATHEXT", "PROGRAMDATA", "APPDATA", "LOCALAPPDATA", "USERPROFILE", "USERNAME",
                   "HOMEDRIVE", "HOMEPATH", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROCESSOR_ARCHITECTURE"}
        clean_env = {k:v for k,v in os.environ.items() if k.upper() in allowed}
        guest_token=token_hex(32) if not demo or sai_check else ""
        sys.path.insert(0,str(api.parent))
        from campus_full_local import desktop_smtp
        smtp=desktop_smtp(os.environ,permitted=not demo and not sai_check)
        smtp_ready=bool(smtp)
        server_env = {**clean_env, **provider, **smtp}
        if guest_token:
            server_env["GUET_CAMPUS_GUEST_CLOUD_TOKEN"]=guest_token
        options = (["--synthetic-test", "--minutes", "120"] if demo else
                   ["--keep-while-parent", "--dashscope-live", "--dashscope-direct-send"])
        if sai_check:
            options += ["--dashscope-sai-check","--dashscope-direct-send"]
        if shared is not None:
            options.append("--shared-regulation-models")
        assets = package / "runtime" / "regulations"
        deps = package / "runtime" / "rag-deps"
        backend = subprocess.Popen([sys.executable,"-I","-B",str(api),"--pg-config",str(spec),
                                    "--regulations-assets",str(assets),"--deps",str(deps),
                                    "--parent-pid",str(os.getpid()),*options],
                                   cwd=service_root, env=server_env, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   creationflags=_NO_WINDOW, text=True)
        for name in provider:
            server_env.pop(name, None)
        provider.clear()
        for key in smtp:
            server_env.pop(key,None)
        smtp.clear()
        server_env.pop("GUET_CAMPUS_GUEST_CLOUD_TOKEN",None)
        try:
            try:
                origin, ca = ready_application(backend, demo,sai_check=sai_check)
            except Exception:
                if backend.poll() is not None:
                    match = re.fullmatch(r"GUET_FULL_LOCAL_STARTUP_FAILED ((?:dashscope|shared_model)_[a-z_]{1,52})\s*",
                                         backend.stderr.readline(120))
                    if match:
                        raise RuntimeError(match[1]) from None
                raise
            print("GUET_CAMPUS_0918_READY TLS=verified DB=PostgreSQL model="
                  + ("live SAI=two-synthetic-checks" if sai_check else
                     "synthetic school=synthetic" if demo else "live SAI=public-and-authorized-results send=direct classroom=available")
                  + " RAG=local SMTP="+("configured" if smtp_ready else "off") + (" models=shared-verified" if shared is not None else ""), flush=True)
            if not verify:
                clean_env.update(GUET_CAMPUS_SERVICE_ORIGIN=origin,
                                 GUET_CAMPUS_EXPECT_MODE="synthetic-school" if demo else "real-school",
                                 GUET_CAMPUS_FULL_BACKEND="1", GUET_CAMPUS_LOCAL_REGULATIONS="1", NODE_EXTRA_CA_CERTS=str(ca), NO_PROXY="127.0.0.1")
                if not demo or sai_check:
                    clean_env.update(GUET_CAMPUS_DASHSCOPE_LIVE="1", GUET_CAMPUS_DASHSCOPE_DIRECT_SEND="1")
                if guest_token:
                    clean_env["GUET_CAMPUS_GUEST_CLOUD_TOKEN"]=guest_token
                if sai_check:
                    clean_env.update(GUET_CAMPUS_QA_BACKGROUND="1", GUET_CAMPUS_SAI_NATIVE_CHECK="1",
                                     GUET_CAMPUS_SAI_QA_STATE=str(state))
                try:
                    subprocess.run([str(exe)],cwd=exe.parent,env=clean_env,check=True,
                                   timeout=150 if sai_check else None)
                except subprocess.SubprocessError:
                    trace=state/"sai-native-stage.txt"
                    if sai_check and trace.is_file():
                        print(json.dumps({"synthetic_stage":trace.read_text(encoding="utf-8")[-1500:]}),file=sys.stderr,flush=True)
                    raise
                if sai_check:
                    proof=state/"sai-native-proof.json"
                    if not proof.is_file():
                        trace=state/"sai-native-stage.txt"
                        if trace.is_file():
                            print(json.dumps({"synthetic_stage":trace.read_text(encoding="utf-8")[-1500:]}),file=sys.stderr,flush=True)
                        raise RuntimeError("sai_native_proof_missing")
                    row=json.loads(proof.read_text(encoding="utf-8"))
                    print(json.dumps(row),flush=True)
                    if not all(row.get(x) is True for x in ("computed_locally","blocked_mixed","signed_calculation")):
                        raise RuntimeError("synthetic_application_boundary_not_verified")
                    checks=[]
                    for outcome in ("ok","insufficient"):
                        receipt=Queue()
                        Thread(target=lambda: receipt.put(backend.stdout.readline()),daemon=True).start()
                        line=receipt.get(timeout=8)
                        if not line or not line.startswith('{'):
                            raise RuntimeError("sai_provider_receipt_missing")
                        obs=json.loads(line)
                        print(json.dumps(obs),flush=True)
                        if obs.get("kind")!="sai_public_check" or obs.get("outcome")!=outcome:
                            raise RuntimeError("sai_provider_receipt_not_ok")
                        checks.append(obs)
                    proof_path=package/"SAI-VERIFIED.json"
                    write_config(proof_path,{"version":"0.9.18","native":row,"provider":checks[0],
                                             "provider_checks":checks})
        finally:
            if backend.poll() is None:
                backend.terminate()
                backend.wait(timeout=10)


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument("--verify-only",action="store_true")
    p.add_argument("--synthetic-classroom-demo",action="store_true")
    p.add_argument("--sai-demo-check",action="store_true")
    o=p.parse_args()
    package=Path(__file__).resolve().parents[4]
    if os.name!="nt":
        raise RuntimeError("desktop_requires_windows")
    if o.verify_only and o.sai_demo_check:
        p.error("SAI verification requires the synthetic desktop window")
    if o.verify_only or o.synthetic_classroom_demo or o.sai_demo_check:
        with TemporaryDirectory(prefix="guet-campus-gate-096-") as temp:
            owned=Path(temp)/"database-state"
            private_folder(owned)
            run(package,owned,o.verify_only,demo=o.synthetic_classroom_demo or o.sai_demo_check,sai_check=o.sai_demo_check)
    else:
        root=Path(os.environ["LOCALAPPDATA"]).resolve(strict=True)
        state=root/(_NAME+"-Data")
        private_folder(state)
        run(package,state,False)


if __name__=="__main__":
    try:
        main()
    except ModuleNotFoundError as err:
        print("GUET_CAMPUS_0918_RUNTIME_DEPENDENCY " + str(err.name),file=sys.stderr)
        raise SystemExit(1) from None
    except Exception as err:
        reason = str(err) if type(err) is RuntimeError and re.fullmatch(r"[a-z0-9_]{1,72}",str(err)) else type(err).__name__
        print("GUET_CAMPUS_0918_START_FAILED " + reason,file=sys.stderr)
        raise SystemExit(1) from None
