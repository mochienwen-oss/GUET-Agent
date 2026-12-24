"""Boot the same application.app:app in a restricted local desktop profile.

Requires a separate, explicitly stamped, disposable PostgreSQL database on
127.0.0.1. The connection file is private, never printed or read from .env.
"""
from argparse import ArgumentParser
import asyncio
import json
import logging
import os
from pathlib import Path
import re
import socket
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / "scripts" / "runtime"))
import campus_real_local as base


def desktop_smtp(environ, *, permitted):
    """Explicit service-only opt-in. Never load application .env, guessed files, or renderer settings."""
    if not permitted or environ.get("GUET_CAMPUS_SMTP_ENABLED") != "1":
        return {}
    sender=environ.get("QQ_SMTP_SENDER","").strip()
    code=environ.get("QQ_SMTP_AUTH_CODE","").strip()
    if not (re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}@[A-Za-z0-9.-]{1,189}",sender)
            and 1<=len(code)<=256 and all(33<=ord(c)<=126 for c in code)):
        raise ValueError("desktop_smtp_configuration_incomplete")
    return {"QQ_SMTP_SENDER":sender,"QQ_SMTP_AUTH_CODE":code,"GUET_CAMPUS_SMTP_ENABLED":"1"}


def isolated_config(path):
    p = Path(path).resolve(strict=True)
    if not p.is_file() or p.stat().st_size > 2048:
        raise ValueError("desktop_database_config_invalid")
    config = json.loads(p.read_text(encoding="utf-8"))
    if type(config) is not dict or set(config) != {"port", "database", "user", "password", "nonce"}:
        raise ValueError("desktop_database_config_invalid")
    if not isinstance(config["port"], int) or not 1024 <= config["port"] <= 65535:
        raise ValueError("desktop_database_config_invalid")
    for name, mask in {"database": r"guet_desktop_[a-f0-9]{12}", "user": r"guet_desk_[a-f0-9]{12}",
                       "password": r"[a-f0-9]{24,64}", "nonce": r"[a-f0-9]{32}"}.items():
        if not isinstance(config[name], str) or not re.fullmatch(mask, config[name]):
            raise ValueError("desktop_database_config_invalid")
    return config


def isolated_app(origin, args):
    # Import Windows bootstrap first, before SQLAlchemy/httpx's platform flags.
    sys.path.insert(0, str(_ROOT / "backend"))
    from core import platform_boot  # noqa: F401
    from pydantic_settings import BaseSettings
    import psycopg
    from sqlalchemy import URL

    if "core.config" in sys.modules or "database.db" in sys.modules:
        raise RuntimeError("desktop_profile_requires_fresh_process")
    conf = args.configuration
    with psycopg.connect(host="127.0.0.1", port=conf["port"], user=conf["user"],
                         password=conf["password"], dbname=conf["database"],
                         sslmode="disable", connect_timeout=4) as connection:
        marks = connection.execute("SELECT nonce FROM public.desktop_runtime_stamp LIMIT 2").fetchall()
        if marks != [(conf["nonce"],)]:
            raise RuntimeError("desktop_database_not_verified")
        if args.dashscope_probe or args.dashscope_live_fixture or args.dashscope_live_check:
            tables = connection.execute(
                "SELECT tablename FROM pg_catalog.pg_tables WHERE schemaname='public' ORDER BY tablename").fetchall()
            if tables != [("desktop_runtime_stamp",)]:
                raise RuntimeError("dashscope_test_requires_fresh_database")
    db = URL.create("postgresql+psycopg", username=conf["user"], password=conf["password"], host="127.0.0.1",
                    port=conf["port"], database=conf["database"], query={"sslmode": "disable"})
    local_url = db.render_as_string(hide_password=False)
    original_init = BaseSettings.__init__

    def local_settings(self, *a, **kw):
        if self.__class__.__module__ == "core.config":
            kw.update(_env_file=None, database_url=local_url, redis_url="",
                      allowed_origins=[origin], admin_username="unavailable-local-admin")
            smtp=getattr(args,'desktop_smtp',{})
            kw.update(qq_smtp_sender=smtp.get('QQ_SMTP_SENDER',''),qq_smtp_auth_code=smtp.get('QQ_SMTP_AUTH_CODE',''))
            if args.regulations_assets:
                shared=getattr(args,"verified_regulation_models",None)
                kw.update(regulations_snapshot_path=str(args.regulations_assets / "regulations.snapshot"),
                          regulations_vectors_path=str(args.regulations_assets / "regulations.vectors.bin"),
                          regulations_bge_model_path=str(shared[0] if shared else args.regulations_assets / "bge-m3"),
                          regulations_bge_device="cpu")
                if shared:
                    kw["regulations_rerank_model_path"]=str(shared[1])
        return original_init(self, *a, **kw)

    with patch.object(BaseSettings, "__init__", local_settings):
        from core.config import settings
    if settings.database_url != local_url or settings.redis_url or settings.allowed_origins != [origin]:
        raise RuntimeError("desktop_profile_invalid_config")
    if args.synthetic_test:
        from security import auth
        auth.SCHOOL_SESSION_SECONDS = args.session_seconds
    from application import desktop_full
    probe, live = None, None
    if args.dashscope_probe:
        from llm.dashscope_probe import from_config
        probe = from_config(_ROOT/"deploy/llm-api.json", args.dashscope_process_key, args.dashscope_key_file)
    if args.dashscope_live_fixture:
        from llm.dashscope_live import FixtureLive
        live = FixtureLive()
    elif args.dashscope_live or args.dashscope_live_check or getattr(args,"dashscope_sai_check",False):
        from llm.dashscope_live import LiveModel
        sai_check=getattr(args,"dashscope_sai_check",False)
        # Only restricted synthetic checks write provider count/status metadata.
        observe = (lambda row: print(json.dumps(row), flush=True)) if args.dashscope_live_check or sai_check else None
        live = LiveModel.from_config(_ROOT/"deploy/llm-api.json", args.dashscope_process_key,
                                     one_call=args.dashscope_live_check, sai_check=sai_check, observe=observe)
    args.dashscope_process_key = None
    desktop_full.activate(origin, args.state_path,
                          synthetic=args.synthetic_test, challenge_seconds=args.challenge_seconds,
                          audit=args.audit, dashscope_probe=probe, dashscope_live=live,
                          dashscope_direct_send=args.dashscope_direct_send,
                          guest_cloud_token=getattr(args,"guest_cloud_token",""))

    from application.app import app
    if not getattr(app.state, "desktop_full", None):
        raise RuntimeError("desktop_shared_application_not_loaded")
    return app


def main():
    parser = ArgumentParser(description="GUET existing FastAPI backend in an explicit desktop local profile")
    parser.add_argument("--pg-config", required=True)
    parser.add_argument("--regulations-assets", type=Path)
    parser.add_argument("--shared-regulation-models", action="store_true")
    parser.add_argument("--deps", type=Path, help="Optional locally installed directory of vetted supplemental dependencies")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--parent-pid", type=int)
    parser.add_argument("--minutes", type=int, default=60)
    parser.add_argument("--keep-while-parent", action="store_true")
    parser.add_argument("--synthetic-test", action="store_true")
    parser.add_argument("--audit", action="store_true")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--dashscope-probe", action="store_true")
    modes.add_argument("--dashscope-live", action="store_true")
    modes.add_argument("--dashscope-live-fixture", action="store_true")
    modes.add_argument("--dashscope-live-check", action="store_true")
    modes.add_argument("--dashscope-sai-check", action="store_true")
    parser.add_argument("--dashscope-key-file", type=Path)
    parser.add_argument("--challenge-seconds", type=int, default=120)
    parser.add_argument("--session-seconds", type=int, default=259200)
    parser.add_argument("--dashscope-direct-send", action="store_true")
    args = parser.parse_args()
    if args.dashscope_direct_send and not (args.dashscope_live or args.dashscope_live_fixture or args.dashscope_sai_check):
        parser.error("direct desktop send requires normal live or isolated live fixture")
    if args.port and not 1024 <= args.port <= 65535:
        parser.error("invalid local port")
    if not 1 <= args.minutes <= 120:
        parser.error("invalid preview lifetime")
    if args.parent_pid is not None and (os.name != "nt" or not 0 < args.parent_pid <= 0xffffffff
                                        or args.parent_pid == os.getpid()):
        parser.error("invalid scoped parent")
    if (not args.synthetic_test and (args.audit or args.challenge_seconds != 120 or args.session_seconds != 259200)) or (
            not 1 <= args.challenge_seconds <= 600 or not 1 <= args.session_seconds <= 259200):
        parser.error("expiry overrides require synthetic mode")
    if args.keep_while_parent and (args.parent_pid is None or not args.dashscope_live):
        parser.error("desktop lifetime requires its live Windows parent")
    test_model = args.dashscope_probe or args.dashscope_live_fixture or args.dashscope_live_check or args.dashscope_sai_check
    if ((test_model and not args.synthetic_test) or (args.dashscope_live and args.synthetic_test)
            or (args.dashscope_key_file and not args.dashscope_probe)):
        parser.error("DashScope development tests require a fresh synthetic school profile")
    # Only this named variable may reach the live API process.
    args.dashscope_process_key = os.environ.get("DASHSCOPE_API_KEY") if (
        args.dashscope_probe or args.dashscope_live or args.dashscope_live_check or args.dashscope_sai_check) else None
    # Runtime IPC capability, separate from school auth and provider key.
    candidate=os.environ.get("GUET_CAMPUS_GUEST_CLOUD_TOKEN","")
    args.guest_cloud_token=(candidate if re.fullmatch(r"[0-9a-f]{64}",candidate)
                            and (args.dashscope_live or args.dashscope_sai_check) else "")
    try:
        args.desktop_smtp=desktop_smtp(os.environ,permitted=not args.synthetic_test)
    except ValueError:
        parser.error('desktop_smtp_configuration_incomplete')
    # The process never inherits a complete environment, any proxy, or other provider credentials.
    for name in tuple(os.environ):
        if name.upper() not in {"SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "TEMP", "TMP", "PATH"}:
            del os.environ[name]
    if args.regulations_assets:
        # This process serves the portable CPU stack. Bound intra-op workers before Torch
        # is imported; the launcher intentionally strips all inherited tuning variables.
        workers=str(min(4,os.cpu_count() or 1))
        os.environ.update(OMP_NUM_THREADS=workers,MKL_NUM_THREADS=workers,
                          TOKENIZERS_PARALLELISM="false",HF_HUB_OFFLINE="1",TRANSFORMERS_OFFLINE="1")
        assets = args.regulations_assets
        if (not assets.is_absolute() or assets.resolve(strict=True) != assets or
                not (assets / "regulations.snapshot").is_file() or
                not (assets / "regulations.vectors.bin").is_file() or
                (not args.shared_regulation_models and not (assets / "bge-m3").is_dir())):
            parser.error("invalid read-only regulations assets")
    if args.deps:
        deps = args.deps.resolve(strict=True)
        if not deps.is_dir():
            parser.error("invalid local dependency directory")
        sys.path.insert(0, str(deps))
    logging.disable(logging.CRITICAL)
    try:
        if args.shared_regulation_models:
            if not args.regulations_assets:
                raise RuntimeError("shared_model_assets_required")
            from shared_regulations_models import verified_models
            args.verified_regulation_models=verified_models()
        args.configuration = isolated_config(args.pg_config)
        prefix = "guet-full-desktop-synthetic-" if args.synthetic_test else "guet-full-desktop-real-"
        with TemporaryDirectory(prefix=prefix) as scratch, socket.socket(socket.AF_INET) as listener:
            args.state_path = Path(scratch)
            listener.bind(("127.0.0.1", args.port))
            listener.listen(32)
            listener.setblocking(False)
            with patch.object(base, "isolated_app", isolated_app):
                asyncio.run(base.serve(args.state_path, listener, args))
    except Exception as error:
        name = "" if not isinstance(error, ModuleNotFoundError) else " " + str(error.name or "")
        safe = str(error) if type(error) is RuntimeError and re.fullmatch(r"(?:dashscope|shared_model)_[a-z_]{1,48}",str(error)) else type(error).__name__
        print("GUET_FULL_LOCAL_STARTUP_FAILED " + safe + name, file=sys.stderr, flush=True)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
