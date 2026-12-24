# -*- coding: utf-8 -*-
"""TronClass 教学门户（courses.guet.edu.cn）只读接入。

站点是智园 TronClass，前端 Angular 1.9.9，数据全部走同源 REST/JSON。
本模块只做三件事：
1. 用项目登录会话里已有的学校 cookie（含 CAS 的 CASTGC）换到 TronClass 自己的
   session / role_token，换取过程不接触密码、不落盘；
2. 读取只读接口并收敛成统一条目结构（公告 / 作业 / 活动 / 通知）；
3. 供 SSE 推送层判断「是否需要重新拉一次」。

安全边界（对齐 docs/frontend/10-portal-tronclass-crawl.md 第 5 节）：
· 只发 GET，绝不调用 markNotificationsAsRead 之类会改学校侧状态的接口；
· 不打开「作业详情 / 活动详情」页面——实测打开会自动把学校侧标为已读；
· TronClass cookie 只放进程内缓存，按项目登录会话隔离，不进数据库、不进日志。
"""
from __future__ import annotations

import json as jsonlib
import re
import threading
import time
from datetime import datetime, timezone

import httpx

from core.errors import ApiError
from security import school_auth

BASE = 'https://courses.guet.edu.cn'
TIMEOUT = 20.0
USER_AGENT = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36')

# TronClass 会话在服务端的缓存时长；门户 session cookie 自身约 12 小时有效，
# 这里取 30 分钟并「用前校验」，避免拿一个已经失效的 cookie 反复打接口。
SESSION_TTL = 30 * 60

_lock = threading.Lock()
_cache = {}


# ---------------------------------------------------------------- 会话管理

def read_error_state(error):
    """Bounded status for a portal failure; never project upstream text or credentials."""
    if error.status_code == 428 and error.message == 'portal_mfa_required':
        return 'needs_mfa'
    if error.status_code == 403:
        return 'denied'
    if error.status_code in (401, 428):
        return 'needs_login'
    return 'failed'


def _jar(cookies):
    jar = httpx.Cookies()
    for cookie in cookies or ():
        domain = (cookie.get('domain') or '').lstrip('.')
        if domain != 'guet.edu.cn' and not domain.endswith('.guet.edu.cn'):
            continue
        jar.set(cookie['name'], cookie['value'], domain=domain,
                path=cookie.get('path') or '/')
    return jar


def _portal_cookies(client):
    out = []
    for cookie in client.cookies.jar:
        domain = (cookie.domain or '').lstrip('.')
        if domain != 'courses.guet.edu.cn':
            continue
        out.append({'name': cookie.name, 'value': cookie.value, 'domain': domain,
                    'path': cookie.path or '/'})
    return out


def _mint(client):
    """用 CAS 的 CASTGC 走一次 TronClass 登录，换回门户自己的 cookie。"""
    try:
        page = client.get(BASE + '/login')
    except httpx.HTTPError:
        raise ApiError(503, '暂时无法连接教学平台，请稍后重试')
    cookies = _portal_cookies(client)
    if any(c['name'] == 'role_token' for c in cookies):
        return cookies
    # 没换到门户 cookie 有两种原因，给前端的提示必须区分：CAS 会话本身失效要
    # 重新登录学校账号；学校把教学平台配置成需要多因子认证时，补一次动态码即可。
    if 'reAuthLoginView' in str(getattr(page, 'url', '') or ''):
        raise ApiError(428, '教学平台要求二次认证，完成一次短信验证码即可读取公告与待办')
    raise ApiError(428, '教学平台登录已失效，请重新登录学校账号')


def session_cookies(token):
    """取当前项目登录会话对应的 TronClass cookie，必要时现场换一次。"""
    now = time.time()
    with _lock:
        cached = _cache.get(token)
        if cached and cached.get('expires', 0) > now:
            return cached['cookies']
    base = school_auth.session_cookies(token)
    if not base:
        raise ApiError(428, '需要先登录学校账号，才能读取公告与待办')
    client = httpx.Client(timeout=TIMEOUT, headers={'User-Agent': USER_AGENT},
                          cookies=_jar(base), follow_redirects=True)
    try:
        cookies = _mint(client)
    finally:
        client.close()
    with _lock:
        entry = _cache.setdefault(token, {})
        entry['cookies'] = cookies
        entry['expires'] = now + SESSION_TTL
    return cookies


def drop_session(token):
    with _lock:
        _cache.pop(token, None)


def cookie_header(token):
    return '; '.join('%s=%s' % (c['name'], c['value']) for c in session_cookies(token))


# ---------------------------------------------------------------- 底层请求

def _client(token):
    return httpx.Client(timeout=TIMEOUT, follow_redirects=False,
                        headers={'User-Agent': USER_AGENT,
                                 'Accept': 'application/json',
                                 'X-Requested-With': 'XMLHttpRequest'},
                        cookies=_jar(session_cookies(token)))


def _get(client, path, token=None):
    try:
        response = client.get(BASE + path)
    except httpx.HTTPError:
        raise ApiError(503, '暂时无法连接教学平台，请稍后重试')
    if response.status_code == 403:
        raise ApiError(403, 'portal_resource_denied')
    if response.status_code in (301, 302, 303, 307, 308, 401):
        # 门户把我们踢回登录页，说明 cookie 过期：清缓存，让前端重新登录。
        if token:
            drop_session(token)
        raise ApiError(428, '教学平台会话已过期，请重新登录学校账号')
    if response.status_code >= 400:
        raise ApiError(502, '教学平台返回异常（%s）' % response.status_code)
    return response


def _get_json(client, path, token=None):
    response = _get(client, path, token)
    try:
        return response.json()
    except ValueError:
        if token:
            drop_session(token)
        raise ApiError(502, '教学平台返回数据格式异常，请稍后重试')


_USER_RE = re.compile(r'userId=(\d+)')
_NAME_RE = re.compile(r'currentUserName[^>]*value="([^"]*)"')


def identity(token):
    """门户没有 /api/me；userId 由服务端渲染进 /user/index 的 ng-init。"""
    with _lock:
        entry = _cache.get(token) or {}
        if entry.get('uid'):
            return {'user_id': entry['uid'], 'name': entry.get('name') or ''}
    client = _client(token)
    try:
        html = _get(client, '/user/index', token).text
    finally:
        client.close()
    found = _USER_RE.search(html)
    if not found:
        raise ApiError(502, '未能识别教学平台账号，请重新登录学校账号')
    name = _NAME_RE.search(html)
    with _lock:
        entry = _cache.setdefault(token, {})
        entry['uid'] = found.group(1)
        entry['name'] = name.group(1) if name else ''
    return {'user_id': found.group(1), 'name': entry['name']}


def user_id(token):
    return identity(token)['user_id']


# ---------------------------------------------------------------- 只读接口

def raw_todos(token, *, require_shape=False):
    client = _client(token)
    try:
        body = _get_json(client, '/api/todos?no-intercept=true', token)
    finally:
        client.close()
    items = body.get('todo_list') if isinstance(body, dict) else None
    if require_shape and not isinstance(items, list):
        raise ApiError(502, 'portal_read_unavailable')
    return [item for item in (items or []) if isinstance(item, dict)]


def raw_bulletins(token, page=1, page_size=20, *, require_shape=False):
    conditions = jsonlib.dumps({'keyword': '', 'start_date': '', 'end_date': '',
                                'course_ids': []}, ensure_ascii=False,
                               separators=(',', ':'))
    path = ('/api/course-bulletins?conditions=' + conditions
            + '&page=%d&page_size=%d' % (max(1, page), max(1, min(50, page_size))))
    client = _client(token)
    try:
        body = _get_json(client, path, token)
    finally:
        client.close()
    if require_shape and (not isinstance(body, dict) or not isinstance(body.get('bulletins'), list)):
        raise ApiError(502, 'portal_read_unavailable')
    return body if isinstance(body, dict) else {}


def raw_notifications(token, limit=20, *, require_shape=False):
    uid = user_id(token)
    client = _client(token)
    try:
        body = _get_json(client, '/ntf/users/%s/notifications?limit=%d'
                         % (uid, max(1, min(50, limit))), token)
    finally:
        client.close()
    items = body.get('notifications') if isinstance(body, dict) else None
    if require_shape and not isinstance(items, list):
        raise ApiError(502, 'portal_read_unavailable')
    return [item for item in (items or []) if isinstance(item, dict)]


# ---------------------------------------------------------------- 归一化

def _iso(value):
    if not value:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value) / 1000.0, tz=timezone.utc).isoformat()
    text = str(value).strip()
    if not text:
        return None
    if text.endswith('Z'):
        text = text[:-1] + '+00:00'
    try:
        return datetime.fromisoformat(text).astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


def _course_url(course_id, suffix='learning-activity'):
    if not course_id:
        return BASE + '/user/index#/'
    return '%s/course/%s/%s' % (BASE, course_id, suffix)


BULLETIN_URL = BASE + '/bulletin-list/#/?type=course'


def todo_item(item):
    return {
        'id': 'todo-%s' % item.get('id'),
        'kind': 'homework',
        'title': str(item.get('title') or '').strip() or '（无标题作业）',
        'course_name': str(item.get('course_name') or ''),
        'course_id': item.get('course_id'),
        'course_code': str(item.get('course_code') or ''),
        'at': _iso(item.get('end_time')),
        'due': _iso(item.get('end_time')),
        'url': _course_url(item.get('course_id')),
        'source': 'todo',
    }


def bulletin_item(item):
    course = item.get('course') if isinstance(item.get('course'), dict) else {}
    course_id = item.get('course_id') or course.get('id')
    author = item.get('created_by') or {}
    return {
        'id': 'bulletin-%s' % item.get('id'),
        'kind': 'bulletin',
        'title': str(item.get('title') or '').strip() or '（无标题公告）',
        'course_name': str(course.get('name') or ''),
        'course_id': course_id,
        'author': str(author.get('name') or ''),
        'at': _iso(item.get('created_at')),
        'url': BULLETIN_URL,
        'source': 'bulletin',
    }


_NOTIFICATION_KINDS = {
    'bulletin_created': 'bulletin',
    'bulletin_updated': 'bulletin',
    'homework_opened_for_submission': 'homework',
    'homework_updated': 'homework',
    'activity_opened': 'activity',
    'activity_updated': 'activity',
    'activity_expiring': 'activity',
    'homework_expiring': 'homework',
    'grade_published': 'grade',
}


def notification_item(item, *, keep_read_state=False):
    payload = item.get('payload') if isinstance(item.get('payload'), dict) else {}
    kind = _NOTIFICATION_KINDS.get(str(item.get('type') or ''), 'other')
    title = (payload.get('bulletin_title') or payload.get('homework_title')
             or payload.get('activity_title') or payload.get('title') or '')
    course_id = payload.get('course_id')
    if kind == 'bulletin':
        url = BULLETIN_URL
    elif kind == 'homework':
        url = _course_url(course_id, 'homework')
    else:
        url = _course_url(course_id)
    return {
        'id': 'ntf-%s' % item.get('id'),
        'kind': kind,
        'title': str(title).strip() or '（无标题提醒）',
        'course_name': str(payload.get('course_name') or ''),
        'course_id': course_id,
        'at': _iso(item.get('timestamp') or payload.get('created_at')),
        'url': url,
        'unread': (item.get('unread') if type(item.get('unread')) is bool else None)
                  if keep_read_state else bool(item.get('unread')),
        'type': str(item.get('type') or ''),
        'source': 'notification',
    }


# ---------------------------------------------------------------- 汇总

def overview(token):
    todos = [todo_item(item) for item in raw_todos(token)]
    page = raw_bulletins(token)
    bulletins = [bulletin_item(item) for item in (page.get('bulletins') or [])
                 if isinstance(item, dict)]
    notifications = [notification_item(item) for item in raw_notifications(token)]
    # 课程公告接口不返回课程名，用待办/提醒里已有的 course_id→name 映射补齐，
    # 免得前端每条都显示「未知课程」。
    names = {}
    for item in todos + notifications:
        if item.get('course_id') and item.get('course_name'):
            names[item['course_id']] = item['course_name']
    for item in bulletins:
        if not item.get('course_name'):
            item['course_name'] = names.get(item.get('course_id'), '')
    todos.sort(key=lambda item: item.get('due') or '9999')
    bulletins.sort(key=lambda item: item.get('at') or '', reverse=True)
    return {
        'identity': identity(token),
        'todos': todos,
        'bulletins': bulletins,
        'notifications': notifications,
        'counts': {'todos': len(todos), 'bulletins': len(bulletins),
                   'unread_notifications': sum(1 for n in notifications if n['unread'])},
        'fetched_at': datetime.now(timezone.utc).isoformat(),
    }
