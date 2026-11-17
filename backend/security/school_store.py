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


def save(username: str, cookies: list[dict]) -> None:
    """保存一个账号的学校 cookie；只留 guet.edu.cn 域。"""
    username = (username or '').strip()
    if not username or not cookies:
        return
    keep = []
    for cookie in cookies:
        domain = str(cookie.get('domain') or '').lstrip('.')
        if domain != 'guet.edu.cn' and not domain.endswith('.guet.edu.cn'):
            continue
        if _usable(cookie):
            keep.append(cookie)
    if not keep:
        return
    payload = json.dumps({'username': username, 'saved_at': int(time.time()), 'cookies': keep},
                         ensure_ascii=False).encode('utf-8')
    token = Fernet(_key()).encrypt(payload)
    path = _path(username)
    tmp = path.with_suffix('.tmp')
    with open(tmp, 'wb') as handle:
        handle.write(token)
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, path)


def load(username: str) -> list[dict] | None:
    """读取并解密；文件缺失、损坏或账号不符时返回 None。"""
    username = (username or '').strip()
    if not username:
        return None
    path = _path(username)
    if not path.exists():
        return None
    try:
        data = json.loads(Fernet(_key()).decrypt(path.read_bytes()))
    except (InvalidToken, ValueError, OSError):
        return None
    if not isinstance(data, dict) or data.get('username') != username:
        return None
    cookies = [cookie for cookie in data.get('cookies') or [] if _usable(cookie)]
    return cookies or None


def clear(username: str) -> None:
    username = (username or '').strip()
    if not username:
        return
    try:
        _path(username).unlink()
    except OSError:
        pass
