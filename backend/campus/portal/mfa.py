# -*- coding: utf-8 -*-
"""教学平台（courses.guet.edu.cn）二次认证：完成一次动态码校验并「信任本设备」。

背景：学校 CAS 把教学平台配置成需要多因子认证。项目只持有 CAS 的 CASTGC 时，
静默换票会被拦在 reAuthLoginView 页，拿不到门户自己的 role_token，于是
「公告 / 待办」读不到（教务 bkjwtest 不受影响，空教室查询照常）。

学校页面本身给了出路：校验一次动态码并勾选「信任此登录设备」后，CAS 会在服务端
记住本机，此后的静默换票与教务系统完全一样。本模块把这次一次性确认封装成
「发码 → 回填 → 记住设备」，复用 security/school_auth.py 的二次验证机件：

· 不新增任何凭据落盘：成功后 cookie 照旧只写 school_store 的 Fernet 加密副本；
· 验证码不落日志、不落库，挑战只存在进程内存，5 分钟过期；
· 请求仍然只允许 *.guet.edu.cn 的 HTTPS 域，仍然不执行学校页面脚本。

安全边界见 docs/frontend/11-portal-sync.md。
"""
from __future__ import annotations

import logging
import re
import threading
import time

import httpx

from core.errors import ApiError
from campus.portal import tronclass
from security import school_auth, school_store

BASE = tronclass.BASE
# 短信验证码本身约 5 分钟有效；挑战与之一致，过期作废需重新获取。
TICKET_TTL = 300

_lock = threading.Lock()
_challenges = {}
logger = logging.getLogger('uvicorn.error')


def _purge():
    now = time.monotonic()
    for key in [k for k, value in list(_challenges.items()) if value['expires'] <= now]:
        entry = _challenges.pop(key, None)
        if entry:
            entry['client'].close()


def _masked(account):
    """学号只露头三位与尾两位，够用户确认是哪个号，不泄露完整学号。"""
    text = str(account or '')
    return text if len(text) <= 5 else text[:3] + '*****' + text[-2:]


def _park(token, client, params):
    """占位存下这次挑战，同一会话只保留最新一次（旧客户端随即关闭）。"""
    with _lock:
        _purge()
        previous = _challenges.pop(token, None)
        if previous:
            previous['client'].close()
        _challenges[token] = {'client': client, 'params': params,
                              'expires': time.monotonic() + TICKET_TTL}


def start(token):
    """发一条动态码：返回 {required: False} 表示本设备已被信任，无需再验证。"""
    client = None
    try:
        cookies = school_auth.session_cookies(token)
        if not cookies:
            raise ApiError(428, '需要先登录学校账号，才能完成教学平台二次认证')
        client = school_auth.client_with_cookies(cookies)
        page = school_auth.follow(client, 'GET', BASE + '/login')
        if 'reAuthLoginView' not in str(page.url):
            # 已经能直接换到门户会话（设备信任票据仍在）：不用再打扰用户。
            client.close()
            logger.info('portal_mfa_not_required')
            return {'required': False}
        params = school_auth.read_reauth_params(page.text)
        channel = school_auth.dynamic_channel(params['reAuthType'])
        if not channel:
            raise ApiError(428, '教学平台要求的是密码类二次验证，请先到学校官网完成一次认证')
        if not params.get('service'):
            raise ApiError(428, '学校二次验证页面结构发生变化，请稍后重试')
        school_auth.send_dynamic_code(client, params)
    except ApiError:
        if client:
            client.close()
        raise
    except school_auth.SchoolAuthError as exc:
        if client:
            client.close()
        raise ApiError(428, str(exc))
    except httpx.HTTPError:
        if client:
            client.close()
        raise ApiError(503, '暂时无法连接学校认证服务器，请稍后重试')
    _park(token, client, params)
    logger.info('portal_mfa_code_sent kind=%s', params['reAuthType'])
    return {'required': True, 'kind': str(params['reAuthType']), 'channel': channel,
            'account': _masked(params.get('reAuthUserId'))}


def verify(token, code):
    """回填验证码 → 换票 → 信任本设备 → 刷新项目内的学校会话。"""
    code = str(code or '').strip()
    if not re.fullmatch(r'\d{4,8}', code):
        raise ApiError(400, '请输入学校发来的数字验证码')
    with _lock:
        _purge()
        item = _challenges.pop(token, None)
    if not item:
        raise ApiError(428, '验证码已过期，请重新获取')
    client, params = item['client'], item['params']
    keep = False
    try:
        school_auth.submit_reauth(client, params, code=code, service=params['service'],
                                  trust_device=True)
        cookies = school_auth.guet_cookies(client)
        username = school_auth.session_username(token)
    except school_auth.SchoolAuthError as exc:
        # 输错码可以原地重试：把这次挑战放回去（仍在 TTL 内），别让用户重新发短信。
        keep = True
        with _lock:
            _challenges.setdefault(token, item)
        raise ApiError(428, str(exc))
    except httpx.HTTPError:
        keep = True
        with _lock:
            _challenges.setdefault(token, item)
        raise ApiError(503, '暂时无法连接学校认证服务器，请稍后重试')
    finally:
        if not keep:
            client.close()
    if not cookies:
        raise ApiError(502, '学校未返回可用的登录会话，请重新登录学校账号')
    school_auth.remember_session(token, cookies, username)
    if username:
        try:
            school_store.save(username, cookies)
        except OSError:
            logger.warning('school_session_store_failed user=%s', username)
    # 换票缓存里还留着「未信任设备」时的旧结论，清掉让下次访问重新换一次。
    tronclass.drop_session(token)
    logger.info('portal_mfa_verified user=%s kind=%s', username or '-', params['reAuthType'])
    return {'ok': True, 'account': _masked(params.get('reAuthUserId'))}
