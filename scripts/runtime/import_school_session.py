"""把浏览器里的学校 CAS 票据导入后端，用于恢复“免二次验证”登录。

背景：学校统一身份认证对“新设备”强制二次验证，后端每次登录都是空 cookie。
`security/school_store.py` 会把成功登录后的票据加密留存，但**第一次**仍需要
一份有效票据。这个脚本就是那次引导：从已登录的浏览器里导出 cookie，写进
后端存储，之后登录页就能走恢复路径。

用法（在仓库根目录）：

    python scripts/runtime/import_school_session.py --username 2401630130 \
        --cookie "CASTGC=xxxxx"

    # 或者从浏览器扩展导出的 JSON（Cookie-Editor 等）：
    python scripts/runtime/import_school_session.py --username 2401630130 \
        --cookies cookies.json

怎么拿到 CASTGC：浏览器登录 https://cas.guet.edu.cn 后，开发者工具 →
Application → Cookies → https://cas.guet.edu.cn → 复制 CASTGC 的值
（它是 HttpOnly，`document.cookie` 读不到）。

注意：票据等价于该账号的教务访问权。导入后文件以 Fernet 加密保存，
退出登录会删除；不要把它提交到版本库或发给别人。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / 'backend'))

from security import school_store  # noqa: E402

DEFAULT_DOMAIN = 'cas.guet.edu.cn'


def _normalize(items):
    cookies = []
    for item in items:
        if not isinstance(item, dict) or not item.get('name'):
            continue
        cookies.append({
            'name': str(item['name']),
            'value': str(item.get('value') or ''),
            'domain': str(item.get('domain') or DEFAULT_DOMAIN),
            'path': str(item.get('path') or '/'),
            'secure': bool(item.get('secure', True)),
            'httpOnly': bool(item.get('httpOnly', True)),
            'domainSpecified': bool(item.get('domainSpecified', True)),
            'expires': item.get('expires') if isinstance(item.get('expires'), (int, float)) else None,
        })
    return cookies


def main() -> int:
    parser = argparse.ArgumentParser(description='导入学校 CAS cookie 到后端加密存储')
    parser.add_argument('--username', required=True, help='学号 / 工号')
    parser.add_argument('--cookie', action='append', default=[], metavar='NAME=VALUE',
                        help='直接给一条 cookie，可重复；域名默认 cas.guet.edu.cn')
    parser.add_argument('--cookies', help='浏览器扩展导出的 JSON 文件')
    args = parser.parse_args()

    items = []
    if args.cookies:
        raw = json.loads(Path(args.cookies).read_text(encoding='utf-8'))
        items.extend(raw if isinstance(raw, list) else [raw])
    for pair in args.cookie:
        name, _, value = pair.partition('=')
        if name.strip():
            items.append({'name': name.strip(), 'value': value})

    cookies = _normalize(items)
    if not cookies:
        print('没有可导入的 cookie。用 --cookie "CASTGC=..." 或 --cookies 文件。')
        return 1

    school_store.save(args.username.strip(), cookies)
    print('已写入 %d 条 cookie（%s）。' % (len(cookies), ', '.join(c['name'] for c in cookies)))
    print('下一步：刷新登录页，应自动恢复；若仍回到密码表单，说明票据已失效。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
