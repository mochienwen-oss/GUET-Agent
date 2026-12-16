"""Run the isolated synthetic campus API over verified TLS on 127.0.0.1.

Use the project's dependency interpreter: python -I -B scripts/runtime/campus_local.py
Only this process is configured; no platform trust store or project dotenv is read.
"""
from argparse import ArgumentParser
import asyncio
from datetime import UTC, datetime, timedelta
import ipaddress
import json
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


def certificates(folder):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    now = datetime.now(UTC)
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    server_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'GUET synthetic fixture CA')])
    leaf_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, '127.0.0.1')])

    def base(subject, key):
        return (x509.CertificateBuilder().issuer_name(ca_name).subject_name(subject)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=1)))

    ca = base(ca_name, ca_key).add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
    ca = ca.add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
    ca = ca.add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False),
                          critical=True).sign(ca_key, hashes.SHA256())
    leaf = base(leaf_name, server_key).add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
    leaf = leaf.add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
    leaf = leaf.add_extension(x509.KeyUsage(True, False, True, False, False, False, False, False, False),
                              critical=True)
    leaf = leaf.add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]),
                              critical=False)
    leaf = leaf.add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
    leaf = leaf.sign(ca_key, hashes.SHA256())
    ca_path, cert_path, key_path = (folder / name for name in ('ca.pem', 'server.pem', 'server-key.pem'))
    ca_path.write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    cert_path.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(server_key.private_bytes(serialization.Encoding.PEM,
                         serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return ca_path, cert_path, key_path


def isolated_app(origin, args):
    sys.path.insert(0, str(ROOT / 'backend'))
    from pydantic_settings import BaseSettings
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool
    original = BaseSettings.__init__

    def init_local(self, *a, **kw):
        if self.__class__.__module__ != 'core.config':
            return original(self, *a, **kw)
        return original(self, *a, _env_file=None, database_url='sqlite://',
                        redis_url='', allowed_origins=[origin], admin_username='fixture-disabled-admin', **kw)

    # Isolated program only: never instantiate the normal project singleton with dotenv enabled.
    with patch.object(BaseSettings, '__init__', init_local):
        from core.config import settings
    if settings.database_url != 'sqlite://' or settings.redis_url:
        raise RuntimeError('isolated fixture settings required')

    def auth_memory_engine(url, **kw):
        if url != 'sqlite://':
            raise RuntimeError('isolated fixture database required')
        kw['connect_args'] = {'check_same_thread': False}
        return create_engine(url, poolclass=StaticPool, **kw)

    # Only this initial import binds the real auth dependency to a single process-local DB.
    if 'database.db' in sys.modules:
        raise RuntimeError('fixture requires a fresh process')
    with patch('sqlalchemy.create_engine', auth_memory_engine):
        from database import db
    if not isinstance(db.engine.pool, StaticPool):
        raise RuntimeError('isolated fixture database required')
    from security import auth
    auth.SCHOOL_SESSION_SECONDS = args.session_seconds
    from application.campus_local import create_app

    def audit(method, path, status):
        print(json.dumps({'kind': 'request', 'method': method, 'path': path, 'status': status}), flush=True)

    return create_app(catalog_path=args.catalog, challenge_seconds=args.challenge_seconds,
                      audit=audit if args.audit else None)


async def shutdown_with_parent(server, pid):
    from ctypes import WinDLL, wintypes

    kernel = WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE; no process modification.
    if not handle:
        server.should_exit = True
        return
    try:
        while kernel.WaitForSingleObject(handle, 0) == 258:  # WAIT_TIMEOUT means still alive.
            await asyncio.sleep(.4)
        server.should_exit = True
    finally:
        kernel.CloseHandle(handle)


async def run_server(folder, listener, args):
    import uvicorn
    origin = f'https://127.0.0.1:{listener.getsockname()[1]}'
    ca, cert, key = certificates(folder)
    config = uvicorn.Config(isolated_app(origin, args), ssl_certfile=str(cert), ssl_keyfile=str(key),
                            access_log=False, proxy_headers=False, log_level='critical', lifespan='on',
                            timeout_keep_alive=5, limit_concurrency=32, timeout_graceful_shutdown=2)
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve(sockets=[listener]))
    while not server.started:
        if task.done():
            await task
            raise RuntimeError('synthetic fixture could not start')
        await asyncio.sleep(0.01)
    print(json.dumps({'kind': 'ready', 'origin': origin, 'ca_cert': str(ca)}), flush=True)
    watcher = asyncio.create_task(shutdown_with_parent(server, args.parent_pid)) if args.parent_pid else None
    try:
        await task
    finally:
        if watcher:
            watcher.cancel()


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=0)
    parser.add_argument('--catalog', type=Path, default=None)
    parser.add_argument('--challenge-seconds', type=int, default=120)
    parser.add_argument('--session-seconds', type=int, default=3 * 86400)
    parser.add_argument('--audit', action='store_true')
    parser.add_argument('--parent-pid', type=int, default=None,
                        help='stop safely when this verified launcher PID exits (Windows only)')
    args = parser.parse_args()
    if not (args.port == 0 or 1024 <= args.port <= 65535) or not (1 <= args.challenge_seconds <= 600) or not (
            1 <= args.session_seconds <= 3 * 86400):
        parser.error('invalid fixture port or expiry')
    if args.catalog and not args.catalog.is_absolute():
        parser.error('catalog path must be absolute')
    if args.parent_pid is not None and (os.name != 'nt' or not (0 < args.parent_pid <= 0xffffffff) or
                                        args.parent_pid == os.getpid()):
        parser.error('parent-pid must identify a separate Windows launcher process')
    # Ignore inherited vendor/model/DB, proxy, dotenv and TLS override environment variables.
    for name in tuple(os.environ):
        if name.upper() not in {'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'PATH', 'SYSTEMDRIVE'}:
            del os.environ[name]
    with TemporaryDirectory(prefix='guet-campus-fixture-') as directory, socket.socket(socket.AF_INET) as listener:
        listener.bind(('127.0.0.1', args.port))
        listener.listen(32)
        listener.setblocking(False)
        asyncio.run(run_server(Path(directory), listener, args))


if __name__ == '__main__':
    main()
