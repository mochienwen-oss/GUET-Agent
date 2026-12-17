"""Start a local HTTPS desktop preview for GUET auth/timetable only, without RAG."""
from argparse import ArgumentParser
import asyncio
import json
import logging
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / 'scripts' / 'runtime'))
from campus_local import certificates, shutdown_with_parent


def isolated_app(origin, args):
    from pydantic_settings import BaseSettings
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool

    backend = _ROOT / 'backend'
    sys.path.insert(0, str(backend))
    if 'core.config' in sys.modules or 'database.db' in sys.modules:
        raise RuntimeError('fresh_local_process_required')
    original = BaseSettings.__init__

    def local_settings(self, *a, **kw):
        if self.__class__.__module__ == 'core.config':
            kw.update(_env_file=None, database_url='sqlite://', redis_url='',
                      allowed_origins=[origin], admin_username='unavailable-local-admin')
        return original(self, *a, **kw)

    with patch.object(BaseSettings, '__init__', local_settings):
        from core.config import settings
    if settings.database_url != 'sqlite://' or settings.redis_url or settings.allowed_origins != [origin]:
        raise RuntimeError('local_settings_required')

    def memory_engine(url, **kw):
        if str(url) != 'sqlite://':
            raise RuntimeError('memory_db_required')
        kw['connect_args'] = {**kw.get('connect_args', {}), 'check_same_thread': False}
        return create_engine(url, poolclass=StaticPool, **kw)

    with patch('sqlalchemy.create_engine', memory_engine):
        from database import db
    if not isinstance(db.engine.pool, StaticPool):
        raise RuntimeError('memory_db_required')
    if args.synthetic_test:
        from security import auth
        auth.SCHOOL_SESSION_SECONDS = args.session_seconds

    from application import campus_real_local as implementation
    for module in (implementation, implementation.routes, implementation.school_auth, implementation.schedule):
        if not Path(module.__file__).resolve().is_relative_to(backend):
            raise RuntimeError('unexpected_school_module')

    def audit(method, path, status):
        print(json.dumps({'kind': 'request', 'method': method, 'path': path, 'status': status}), flush=True)

    return implementation.create_app(origin, synthetic=args.synthetic_test,
                                     challenge_seconds=args.challenge_seconds,
                                     audit=audit if args.synthetic_test and args.audit else None)


async def serve(folder, listener, args):
    import uvicorn
    origin = f'https://127.0.0.1:{listener.getsockname()[1]}'
    ca, leaf, key = certificates(folder)
    config = uvicorn.Config(isolated_app(origin, args), ssl_certfile=str(leaf), ssl_keyfile=str(key),
                            access_log=False, proxy_headers=False, log_level='critical', lifespan='on',
                            timeout_keep_alive=5, limit_concurrency=32, timeout_graceful_shutdown=2)
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve(sockets=[listener]))
    observer = asyncio.create_task(shutdown_with_parent(server, args.parent_pid)) if args.parent_pid else None
    try:
        while not server.started:
            if task.done():
                await task
                raise RuntimeError('local_school_preview_not_ready')
            await asyncio.sleep(.025)
        print(json.dumps({'kind': 'ready', 'origin': origin, 'ca_cert': str(ca),
                          'mode': 'synthetic-school' if args.synthetic_test else 'real-school'}), flush=True)
        if getattr(args, "keep_while_parent", False):
            await task
        else:
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=60 * args.minutes)
            except TimeoutError:
                server.should_exit = True
                await task
    finally:
        if observer:
            observer.cancel()


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--parent-pid', type=int)
    parser.add_argument('--minutes', type=int, default=60)
    parser.add_argument('--synthetic-test', action='store_true')
    parser.add_argument('--audit', action='store_true')
    parser.add_argument('--challenge-seconds', type=int, default=120)
    parser.add_argument('--session-seconds', type=int, default=259200)
    args = parser.parse_args()
    if args.port != 0 and not 1024 <= args.port <= 65535:
        parser.error('invalid scoped port')
    if not 1 <= args.minutes <= 120:
        parser.error('invalid preview lifetime')
    if args.parent_pid is not None and (os.name != 'nt' or not 0 < args.parent_pid <= 0xffffffff
                                        or args.parent_pid == os.getpid()):
        parser.error('invalid scoped Windows launcher PID')
    if (not args.synthetic_test and (args.audit or args.challenge_seconds != 120 or args.session_seconds != 259200)) or (
            not 1 <= args.challenge_seconds <= 600 or not 1 <= args.session_seconds <= 259200):
        parser.error('audit and expiry controls are available only in synthetic-test mode')
    for name in tuple(os.environ):
        if name.upper() not in {'SYSTEMROOT', 'WINDIR', 'SYSTEMDRIVE', 'TEMP', 'TMP', 'PATH'}:
            del os.environ[name]
    logging.disable(logging.CRITICAL)
    prefix = 'guet-campus-real-synthetic-' if args.synthetic_test else 'guet-campus-real-'
    try:
        with TemporaryDirectory(prefix=prefix) as directory, socket.socket(socket.AF_INET) as listener:
            listener.bind(('127.0.0.1', args.port))
            listener.listen(32)
            listener.setblocking(False)
            asyncio.run(serve(Path(directory), listener, args))
    except Exception as error:
        print(f'GUET_CAMPUS_REAL_STARTUP_FAILED {type(error).__name__}', file=sys.stderr, flush=True)
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
