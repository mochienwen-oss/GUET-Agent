"""学校 CAS cookie 的加密落盘缓存。

为什么需要它：学校统一身份认证对“新设备”强制二次验证，而浏览器靠一张长期
“信任此设备”票据免验证。后端每次登录都是空 cookie，因此总被当成新设备。
把成功登录后的 guet.edu.cn cookie（含 CAS 的 CASTGC 与信任票据）加密存下来，
下次登录先用它换 service ticket，就能在票据有效期内跳过密码与二次验证。

安全边界（与“只放内存”的旧实现相比，这里的取舍必须写清楚）：
- 只保存 guet.edu.cn 域 cookie；不写数据库、不进日志、不返回给前端。
- Fernet 加密，密钥文件与密文分离；目录与密钥尽力收紧到 0700/0600。
- 恢复接口只允许本机回环访问（见 routers/auth.py），避免变成“知道学号就能登录”。
- 退出登录时删除对应账号的落盘文件。
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from core.paths import BACKEND_ROOT

ROOT = BACKEND_ROOT / 'data' / 'school_sessions'


def _directory() -> Path:
    ROOT.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(ROOT, 0o700)
    except OSError:
        pass
    return ROOT


def _key() -> bytes:
    path = _directory() / '.key'
    if path.exists():
        return path.read_bytes().strip()
    key = Fernet.generate_key()
    try:
        handle = os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb')
    except FileExistsError:
        return path.read_bytes().strip()
    with handle:
        handle.write(key)
    return key


def _path(username: str) -> Path:
    digest = hashlib.sha256(username.strip().encode('utf-8')).hexdigest()[:24]
    return _directory() / (digest + '.enc')


def _usable(cookie: dict) -> bool:
    if not isinstance(cookie, dict) or not cookie.get('name'):
        return False
    expires = cookie.get('expires')
    return not isinstance(expires, (int, float)) or expires > time.time()


def usable_cookies(cookies):
    keep = []
    for cookie in cookies or ():
        if not _usable(cookie):
            continue
        domain = str(cookie.get('domain') or '').lstrip('.')
        if domain != 'guet.edu.cn' and not domain.endswith('.guet.edu.cn'):
            continue
        keep.append(cookie)
    return keep


def _write(path, data):
    token = Fernet(_key()).encrypt(json.dumps(data, ensure_ascii=False).encode("utf-8"))
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        tmp = Path(handle.name)
        handle.write(token)
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _read(path):
    if not path.exists():
        return None
    try:
        data = json.loads(Fernet(_key()).decrypt(path.read_bytes()))
    except (InvalidToken, ValueError, OSError):
        return None
    return data if isinstance(data, dict) else None


def save(username: str, cookies: list[dict], *, saved_at=None) -> None:
    """保存一个账号的学校 cookie；只留 guet.edu.cn 域。"""
    username = (username or '').strip()
    keep = usable_cookies(cookies)
    if username and keep:
        _write(_path(username), {"username": username, "saved_at": saved_at or int(time.time()), "cookies": keep})


def load(username: str) -> tuple[list[dict], int] | None:
    """读取可用票据及其首次登录时间。"""
    username = (username or '').strip()
    if not username:
        return None
    from security.auth import SCHOOL_SESSION_SECONDS

    data = _read(_path(username))
    if (not data or data.get("username") != username
            or time.time() >= data.get("saved_at", 0) + SCHOOL_SESSION_SECONDS):
        return None
    cookies = usable_cookies(data.get("cookies") or [])
    return (cookies, data["saved_at"]) if cookies else None


def _session_path(token):
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    return _directory() / ("session-" + digest + ".enc")


def save_session(token, username, cookies, expires):
    _write(_session_path(token), {"username": username, "cookies": cookies, "expires": expires})


def load_session(token):
    path = _session_path(token)
    data = _read(path)
    if not data:
        return None
    if data["expires"] <= time.time():
        path.unlink(missing_ok=True)
        return None
    data["cookies"] = usable_cookies(data.get("cookies") or [])
    return data if data["cookies"] else None


def clear_session(token):
    path = _session_path(token)
    data = _read(path)
    path.unlink(missing_ok=True)
    return data.get("username", "") if data else ""


def clear(username: str) -> None:
    username = (username or '').strip()
    if not username:
        return
    try:
        _path(username).unlink()
    except OSError:
        pass
