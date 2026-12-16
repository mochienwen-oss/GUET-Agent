"""School login challenges and server-held school sessions."""
from __future__ import annotations

import ast
import base64
import json
import logging
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from security import school_store

CAS = 'https://cas.guet.edu.cn/authserver'
# 与真实浏览器一致的 UA：裸 "Mozilla/5.0" 会让学校风控把请求判成脚本。
USER_AGENT = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36')
# 与真实登录成功时 CAS 使用的 service 一致（抓包证实），登录后 CAS 出票会重定向到
# /student/sso/login?ticket=... 再由教务 302 到 /student/home。
SERVICE = 'https://bkjwtest.guet.edu.cn/student/sso/login'
# 教务会话存在性接口（真实页面每次进主页都会调用，返回 accountAssoc / loginDateTime）。
LOGIN_INFO = 'https://bkjwtest.guet.edu.cn/student/home/get-account-login-info'
CHARS = 'ABCDEFGHJKMNPQRSTWXYZabcdefhijkmnprstwxyz2345678'
TTL = 300
# loginDateTime 只用于诊断日志：它是教务维护的「账号最近一次登录时间」，SSO 票据登录
# 常常不刷新。超过该阈值仅记录一条 info，不阻断登录。
STALE_SECONDS = 600
_lock = threading.Lock()
_challenges = {}
logger = logging.getLogger('uvicorn.error')


class SchoolAuthError(Exception):
    pass


class ReauthChallengeExpired(SchoolAuthError):
    pass


class ReauthCodeRejected(SchoolAuthError):
    pass


def _allowed(url):
    parsed = urlparse(str(url))
    return parsed.scheme == 'https' and not parsed.username and not parsed.password and (parsed.hostname == 'guet.edu.cn' or
                                       (parsed.hostname or '').endswith('.guet.edu.cn'))


def _request(client, method, url, **kwargs):
    # Keep every redirect inside the school's HTTPS domain.
    for _ in range(12):
        if not _allowed(url):
            raise SchoolAuthError('学校登录跳转到未允许的地址')
        response = client.request(method, url, follow_redirects=False, **kwargs)
        if not response.is_redirect:
            return response
        target = response.headers.get('location')
        if not target:
            raise SchoolAuthError('学校登录跳转无效')
        url = str(response.url.join(target))
        parsed = urlparse(url)
        if (parsed.scheme == 'http' and not parsed.username and not parsed.password and parsed.port in (None, 80)
                and (parsed.hostname == 'guet.edu.cn' or (parsed.hostname or '').endswith('.guet.edu.cn'))):
            url = parsed._replace(scheme='https', netloc=parsed.hostname).geturl()
        if response.status_code in (301, 302, 303):
            method, kwargs = 'GET', {}
    raise SchoolAuthError('学校登录跳转次数过多')


def _purge():
    now = time.monotonic()
    for key, value in list(_challenges.items()):
        if value['expires'] <= now and not value.get('busy'):
            _challenges.pop(key)['client'].close()


def _age_seconds(stamp):
    """loginDateTime 距当前的最小间隔（秒）；无法解析返回 None。

    学校接口给的是不带时区的本地时间，无法确定是北京时间还是 UTC，所以按「本机时间」
    与「UTC 时间」各算一次，取绝对值较小者，避免时区解释错误把正常登录判成旧会话。
    """
    try:
        moment = datetime.strptime(str(stamp).strip(), '%Y-%m-%d %H:%M:%S')
    except (TypeError, ValueError):
        return None
    return min(abs((reference - moment).total_seconds())
               for reference in (datetime.now(), datetime.utcnow()))


def _login_info(client):
    """确认教务会话真实有效：返回账号登录信息，失败返回 None。

    以 /student/home/get-account-login-info 为准——它是主页自身就会调用的接口，返回
    accountAssoc（内部账号 id）与本次登录时间。不再解析 /student/my/account 的 DOM：
    该路径在真实流量中从未出现，且单页应用的输入框不会有服务端回填的学号。
    """
    try:
        response = _request(client, 'GET', LOGIN_INFO)
    except SchoolAuthError:
        raise
    if response.status_code != 200 or not response.headers.get('content-type', '').lower().startswith('application/json'):
        logger.warning('school_login_info_unavailable status=%s', response.status_code)
        return None
    try:
        data = response.json()
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get('accountAssoc'), int):
        return None
    return data


def _encrypt(password, salt):
    if len(salt.encode('utf-8')) != 16:
        raise SchoolAuthError('学校登录页面发生变化')
    random_text = lambda n: ''.join(secrets.choice(CHARS) for _ in range(n))
    data = (random_text(64) + password).encode('utf-8')
    padder = padding.PKCS7(128).padder()
    body = padder.update(data) + padder.finalize()
    encryptor = Cipher(algorithms.AES(salt.encode('utf-8')), modes.CBC(random_text(16).encode('ascii'))).encryptor()
    return base64.b64encode(encryptor.update(body) + encryptor.finalize()).decode('ascii')


def _guet_cookies(client):
    """收集学校域 cookie（含 CAS 的 CASTGC 与设备信任票据）。"""
    cookies = []
    for cookie in client.cookies.jar:
        domain = cookie.domain.lstrip('.')
        if domain != 'guet.edu.cn' and not domain.endswith('.guet.edu.cn'):
            continue
        cookies.append({'name': cookie.name, 'value': cookie.value, 'domain': cookie.domain,
                        'path': cookie.path or '/', 'secure': bool(cookie.secure),
                        'httpOnly': cookie.has_nonstandard_attr('HttpOnly'),
                        'domainSpecified': cookie.domain_specified, 'expires': cookie.expires})
    return cookies


_DYNAMIC_TYPES = {
    '3': ('reAuthDynamicCodeType', '短信'),
    '4': ('reAuthWChatDynamicCodeType', '微信'),
    '5': ('reAuthCpdailyDynamicCodeType', '今日校园'),
    '11': ('reAuthEmailDynamicCodeType', '邮箱'),
    '12': ('reAuthDingTalkDynamicCodeType', '钉钉'),
    '13': ('reAuthWeLinkDynamicCodeType', 'WeLink'),
}


def _reauth_params(html):
    """Read only literal parameters; never execute the school's page scripts."""
    # service 是本页要换票的目标系统（教务 = bkjwtest，教学平台 = identity broker），
    # 换票地址必须与页面里的一致，不能套用登录用的 SERVICE。
    names = ('reAuthType', 'pwdEncryptSalt', 'isMultifactor', 'reAuthUserId', 'isSleepAccount', 'service')
    values = {}
    for script in html.select('script:not([src])'):
        source = script.string or script.get_text()
        if not source or 'reAuthParams' not in source:
            continue
        for name in names:
            pattern = (r'(?<![\w$])(?:[\'"]?' + re.escape(name) +
                       r'[\'"]?)\s*[:=]\s*("(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|true|false)')
            for match in re.finditer(pattern, source):
                literal = match.group(1)
                try:
                    if literal in ('true', 'false'):
                        value = literal
                    elif literal.startswith('"'):
                        # 页面里的 reAuthParams 是一段 JSON：URL 会被写成 "https:\/\/..."，
                        # 只有按 JSON 解码才能拿回真实地址（ast.literal_eval 会留下反斜杠）。
                        value = json.loads(literal)
                    else:
                        value = ast.literal_eval(literal)
                except (SyntaxError, ValueError):
                    continue
                if isinstance(value, str) and '\\/' in value:
                    value = value.replace('\\/', '/')
                if not isinstance(value, str) or len(value) > (1024 if name == 'service' else 256):
                    continue
                if name in values and values[name] != value:
                    raise SchoolAuthError('学校二次验证页面存在冲突，请稍后重试')
                values[name] = value
    if 'reAuthType' not in values or 'isMultifactor' not in values:
        raise SchoolAuthError('无法识别学校二次验证方式，请使用学校官网登录')
    if values['isMultifactor'].lower() not in ('true', 'false'):
        raise SchoolAuthError('无法识别学校二次验证方式，请使用学校官网登录')
    kind = values['reAuthType']
    if kind in ('', '2', '7'):
        if len(values.get('pwdEncryptSalt', '').encode('utf-8')) != 16:
            raise SchoolAuthError('学校二次验证页面结构发生变化')
        values['reAuthType'] = '2'
    elif kind in _DYNAMIC_TYPES:
        if not values.get('reAuthUserId'):
            raise SchoolAuthError('学校动态码验证页面结构发生变化')
    elif kind != '10':
        raise SchoolAuthError('学校要求当前尚不支持的验证方式，请使用学校官网登录')
    return values


def _submit_reauth(client, params, password='', code='', service=None, trust_device=False, *, retry_code=False):
    """完成 CAS 二次验证并换票。

    service 缺省仍是教务（保持登录链原样）；门户等其它系统显式传入页面里的
    reAuthParams.service。trust_device=True 时按学校页面的「信任此设备」提交，
    CAS 会记住本机，之后的静默换票不再被多因子认证拦截。
    """
    kind = params['reAuthType']
    target = service or SERVICE
    payload = {
        'service': target, 'reAuthType': kind, 'isMultifactor': params['isMultifactor'],
        'password': _encrypt(password.strip(), params['pwdEncryptSalt']) if kind in ('', '2', '7') else '',
        'dynamicCode': code.strip() if kind in _DYNAMIC_TYPES else '',
        'uuid': '', 'answer1': '', 'answer2': '', 'otpCode': code.strip() if kind == '10' else '',
    }
    if trust_device:
        # 学校页面的「信任此设备」按钮就是把这个字段置 true。
        payload['skipTmpReAuth'] = 'true'
    elif params.get('isSleepAccount') == '0':
        # The school page permits continuing without marking this device trusted.
        payload['skipTmpReAuth'] = 'false'
    response = _request(client, 'POST', CAS + '/reAuthCheck/reAuthSubmit.do', data=payload,
                        headers={'Referer': CAS + '/reAuthCheck/reAuthLoginView.do',
                                 'Origin': 'https://cas.guet.edu.cn'})
    if response.status_code != 200 or not response.headers.get('content-type', '').lower().startswith('application/json'):
        raise SchoolAuthError('学校二次验证未完成，请稍后重试')
    try:
        result = response.json()
    except ValueError as exc:
        raise SchoolAuthError('学校二次验证返回格式异常') from exc
    if not isinstance(result, dict) or 'code' not in result:
        raise SchoolAuthError('学校二次验证返回格式异常')
    # Only an explicit school rejection of a dynamic/TOTP code is retryable.
    # Expired authorisation, ambiguous replies and transport errors are not.
    if retry_code and result['code'] == 'reAuth_failed' and (kind in _DYNAMIC_TYPES or kind == '10'):
        raise ReauthCodeRejected('学校二次验证码未通过，请重新输入')
    if result['code'] in ('reAuth_failed', 'reAuth_unauthorized'):
        raise SchoolAuthError('学校二次验证未通过，请检查验证信息并重新登录')
    # Like the school page, continue to CAS; only the final teaching-system
    # landing and session check below can establish a successful login.
    return _request(client, 'GET', CAS + '/login', params={'service': target})


def send_dynamic_code(client, params):
    """按页面上声明的二次验证方式发一条动态码；由调用方持有 client 与 params。"""
    kind = str(params.get('reAuthType') or '')
    if kind not in _DYNAMIC_TYPES:
        raise SchoolAuthError('此验证方式不支持发送动态码')
    response = _request(client, 'POST', CAS + '/dynamicCode/getDynamicCodeByReauth.do',
                        data={'userName': params['reAuthUserId'],
                              'authCodeTypeName': _DYNAMIC_TYPES[kind][0]},
                        headers={'Referer': CAS + '/reAuthCheck/reAuthLoginView.do',
                                 'Origin': 'https://cas.guet.edu.cn'})
    if response.status_code != 200:
        raise SchoolAuthError('学校动态码发送失败，请稍后重试')
    try:
        data = response.json()
    except ValueError as exc:
        raise SchoolAuthError('学校动态码发送结果无法确认') from exc
    if not isinstance(data, dict) or data.get('res') not in ('success', 'wechat_success', 'cpdaily_success'):
        raise SchoolAuthError('学校未确认动态码已发送，请稍后重试')
    return data


def send_reauth_code(challenge_id, username):
    with _lock:
        _purge()
        item = _challenges.get(challenge_id)
        if not item or item.get('stage') != 'reauth' or item['username'] != username.strip():
            raise ReauthChallengeExpired('验证请求已失效，请重新登录')
        if item.get('busy'):
            raise SchoolAuthError('验证请求正在处理中，请稍候')
        params = item['reauth']
        if params['reAuthType'] not in _DYNAMIC_TYPES:
            raise SchoolAuthError('此验证方式不支持发送动态码')
        item['busy'] = True
    try:
        send_dynamic_code(item['client'], params)
    finally:
        with _lock:
            if _challenges.get(challenge_id) is item:
                item['busy'] = False


# ── 供其它学校系统（教学平台等）复用的二次验证机件 ─────────────────────────
#
# 这些封装只做「把已有的安全边界搬出来」，不改变登录链行为：所有请求仍然必须
# 落在 *.guet.edu.cn 的 HTTPS 域内，仍然不执行学校页面脚本，也仍然不把 cookie
# 交给前端。

def client_with_cookies(cookies):
    """用学校 cookie 建一个客户端；cookie 只注入学校域。"""
    client = httpx.Client(timeout=20.0, headers={'User-Agent': USER_AGENT})
    for cookie in cookies or ():
        client.cookies.set(cookie['name'], cookie['value'],
                           domain=cookie.get('domain') or 'guet.edu.cn',
                           path=cookie.get('path') or '/')
    return client


def follow(client, method, url, **kwargs):
    """按既有跳转链跟随（只允许学校 HTTPS 域）。"""
    return _request(client, method, url, **kwargs)


def read_reauth_params(html):
    """从二次验证页读出参数（只读字面量，不执行脚本）。"""
    return _reauth_params(BeautifulSoup(html, 'html.parser'))


def dynamic_channel(kind):
    """动态码验证方式的中文名；不是动态码方式时返回 None。"""
    entry = _DYNAMIC_TYPES.get(str(kind or ''))
    return entry[1] if entry else None


def submit_reauth(client, params, password='', code='', service=None, trust_device=False):
    """完成一次二次验证并换票（供门户等其它学校系统复用）。"""
    return _submit_reauth(client, params, password=password, code=code,
                          service=service, trust_device=trust_device)


def guet_cookies(client):
    """收集客户端手里的学校域 cookie。"""
    return _guet_cookies(client)


def begin(username):
    username = username.strip()
    if not username or len(username) > 64:
        raise SchoolAuthError('请输入学号或工号')
    client = httpx.Client(timeout=20.0, headers={'User-Agent': USER_AGENT})
    try:
        page = _request(client, 'GET', CAS + '/login', params={'service': SERVICE})
        if page.status_code != 200 or urlparse(str(page.url)).hostname != 'cas.guet.edu.cn':
            raise SchoolAuthError('学校登录页面暂时不可用')
        soup = BeautifulSoup(page.text, 'html.parser')
        salt_node = soup.select_one('#pwdEncryptSalt')
        marker = soup.select_one('[value="userNameLogin"]')
        form = marker.find_parent('form') if marker else None
        execution = form.select_one('[name="execution"]') if form else None
        salt = salt_node.get('value', '') if salt_node else ''
        if not salt or not execution or not execution.get('value'):
            raise SchoolAuthError('学校登录表单结构发生变化')
        check = _request(client, 'GET', CAS + '/checkNeedCaptcha.htl', params={'username': username})
        try:
            needed = check.json()['isNeed']
        except Exception as exc:
            raise SchoolAuthError('无法确认学校验证码要求') from exc
        if not isinstance(needed, bool):
            raise SchoolAuthError('无法确认学校验证码要求')
        image = None
        if needed:
            response = _request(client, 'GET', CAS + '/getCaptcha.htl', params={'_': str(int(time.time() * 1000))})
            if response.status_code != 200 or not response.headers.get('content-type', '').lower().startswith('image/'):
                raise SchoolAuthError('学校验证码获取失败')
            image = 'data:' + response.headers['content-type'].split(';')[0] + ';base64,' + base64.b64encode(response.content).decode('ascii')
        challenge_id = secrets.token_urlsafe(32)
        with _lock:
            _purge()
            _challenges[challenge_id] = {'client': client, 'username': username, 'salt': salt,
                                         'execution': execution['value'], 'needed': needed,
                                         'expires': time.monotonic() + TTL}
        return {'challenge_id': challenge_id, 'captcha_required': needed, 'captcha_image': image}
    except Exception:
        client.close()
        raise


def finish(challenge_id, username, password, captcha, reauth_code=''):
    # Keep the legacy Web route's one-shot credential contract.
    return _finish(challenge_id, username, password, captcha, reauth_code)


def continue_reauth(challenge_id, username, code):
    # Complete only the CAS session that already passed primary authentication.
    return _finish(challenge_id, username, None, '', code, continuation=True)


def cancel_challenge(challenge_id, username):
    with _lock:
        _purge()
        item = _challenges.get(challenge_id)
        if not item or item['username'] != username.strip() or item.get('busy'):
            return
        _challenges.pop(challenge_id)
    item['client'].close()


def clear_challenges():
    # Used only by the isolated desktop host as it shuts down.
    with _lock:
        items = tuple(_challenges.values())
        _challenges.clear()
    for item in items:
        item['client'].close()


def _finish(challenge_id, username, password, captcha, reauth_code, *, continuation=False):
    with _lock:
        _purge()
        item = _challenges.get(challenge_id)
        if continuation and (not item or item['username'] != username.strip()
                or item.get('stage') != 'reauth'
                or not (item['reauth']['reAuthType'] in _DYNAMIC_TYPES or item['reauth']['reAuthType'] == '10')):
            raise ReauthChallengeExpired('验证请求已失效，请重新登录')
        if item and item.get('busy'):
            raise SchoolAuthError('验证请求正在处理中，请稍候')
        if not item:
            raise SchoolAuthError('登录请求已失效，请重新获取验证码')
        if continuation:
            item['busy'] = True
        else:
            _challenges.pop(challenge_id)
    client = item['client']
    keep_client = False
    retryable = False
    try:
        if username.strip() != item['username'] or (not continuation and not password):
            raise SchoolAuthError('登录信息已变更，请重新开始')
        if item.get('stage') == 'reauth':
            if not reauth_code.strip():
                raise SchoolAuthError('请输入学校动态验证码')
            login = _submit_reauth(client, item['reauth'], code=reauth_code, retry_code=continuation)
        else:
            if item['needed'] and not captcha.strip():
                raise SchoolAuthError('请输入学校验证码')
            form = {'username': item['username'], 'password': _encrypt(password, item['salt']),
                    'captcha': captcha.strip(), 'lt': '', 'execution': item['execution'],
                    '_eventId': 'submit', 'cllt': 'userNameLogin', 'dllt': 'generalLogin', 'rememberMe': 'true'}
            login = _request(client, 'POST', CAS + '/login', params={'service': SERVICE}, data=form,
                             headers={'Referer': CAS + '/login', 'Origin': 'https://cas.guet.edu.cn'})
            landed = urlparse(str(login.url))
            if (login.status_code == 200 and landed.hostname == 'cas.guet.edu.cn'
                    and landed.path.rstrip('/') == '/authserver/reAuthCheck/reAuthLoginView.do'):
                params = _reauth_params(BeautifulSoup(login.text, 'html.parser'))
                kind = params['reAuthType']
                if kind in ('', '2', '7'):
                    login = _submit_reauth(client, params, password=password)
                else:
                    next_id = secrets.token_urlsafe(32)
                    with _lock:
                        _purge()
                        _challenges[next_id] = {'client': client, 'username': item['username'],
                                                'stage': 'reauth', 'reauth': params,
                                                'expires': time.monotonic() + TTL}
                    keep_client = True
                    return {'reauth_required': True, 'challenge_id': next_id,
                            'channel': _DYNAMIC_TYPES[kind][1] if kind in _DYNAMIC_TYPES else '身份验证器',
                            'can_send_code': kind in _DYNAMIC_TYPES}
        landed = urlparse(str(login.url))
        if (landed.hostname == 'cas.guet.edu.cn'
                and landed.path.rstrip('/') == '/authserver/reAuthCheck/reAuthLoginView.do'):
            raise SchoolAuthError('学校要求继续完成验证，当前登录尚未完成')
        if login.status_code != 200 or landed.hostname != 'bkjwtest.guet.edu.cn' or landed.path.rstrip('/') != '/student/home':
            html = BeautifulSoup(login.text, 'html.parser')
            error = html.select_one('#showErrorTip')
            tip = error.get_text(' ', strip=True) if error else ''
            category = 'captcha' if '验证码' in tip else ('credentials' if any(x in tip for x in ('密码', '用户名', '账号')) else ('other' if tip else 'none'))
            logger.warning('school_login_rejected host=%s status=%s category=%s landed=%s landed_path=%s',
                           landed.hostname, login.status_code, category, landed.hostname, landed.path)
            # 停在 CAS 域说明凭据/验证码/service 授权被拒；落到别处说明跳转链没走完。
            if category == 'captcha':
                raise SchoolAuthError('学校验证码不正确，请重新获取后重试')
            if category == 'credentials':
                raise SchoolAuthError('账号或密码不正确，请核对后重试')
            if landed.hostname == 'cas.guet.edu.cn':
                raise SchoolAuthError('学校认证未完成，请检查学校登录要求后重试')
            raise SchoolAuthError('学校登录未完成，请稍后重试')
        # 主判据已成立（CAS 为本次输入的账号出票，并落到教务主页）。再用教务自身的
        # 会话接口确认会话真实可用，避免拿到票据但会话未建立。
        info = _login_info(client)
        if not info:
            raise SchoolAuthError('教务会话未建立，请稍后重试')
        # loginDateTime 只做诊断，不参与判定：它是教务维护的「账号最近一次登录时间」，
        # 经 SSO 票据登录时经常不刷新（实测出现过 32 分钟前、甚至两天前的值），拿它
        # 做新鲜度硬判据会把成功的登录误杀。
        age = _age_seconds(info.get('loginDateTime'))
        if age is not None and age > STALE_SECONDS:
            logger.info('school_login_time_not_refreshed loginDateTime=%s age=%ss',
                        info.get('loginDateTime'), int(age))
        cookies = _guet_cookies(client)
        if not cookies:
            raise SchoolAuthError('学校登录会话不可用')
        # 留一份加密副本供下次免验证登录；写入失败不影响本次登录。
        try:
            school_store.save(item['username'], cookies)
        except OSError:
            logger.warning('school_session_store_failed user=%s', item['username'])
        return item['username'], cookies
    except ReauthCodeRejected:
        if continuation and item['expires'] > time.monotonic():
            retryable = True
            raise
        raise ReauthChallengeExpired('验证请求已失效，请重新登录') from None
    finally:
        if continuation:
            with _lock:
                if _challenges.get(challenge_id) is item:
                    if retryable:
                        item['busy'] = False
                        keep_client = True
                    else:
                        _challenges.pop(challenge_id)
        if not keep_client:
            client.close()


def resume(username):
    """用落盘的学校 cookie 换票，返回账号、票据和首次登录时间。

    这条路径不接触密码：CAS 认的是 CASTGC 与设备信任票据。票据过期或学校要求
    重新验证时返回 None，由调用方回退到正常的账号登录流程。
    """
    username = (username or '').strip()
    if not username:
        return None
    saved = school_store.load(username)
    if not saved:
        return None
    saved_cookies, saved_at = saved
    client = httpx.Client(timeout=20.0, headers={'User-Agent': USER_AGENT})
    try:
        for cookie in saved_cookies:
            client.cookies.set(cookie['name'], cookie['value'],
                               domain=cookie.get('domain') or 'guet.edu.cn',
                               path=cookie.get('path') or '/')
        page = _request(client, 'GET', CAS + '/login', params={'service': SERVICE})
        landed = urlparse(str(page.url))
        if (page.status_code != 200 or landed.hostname != 'bkjwtest.guet.edu.cn'
                or landed.path.rstrip('/') != '/student/home'):
            # 票据确实失效（落回 CAS 登录页）才清；网络抖动保留，避免误删。
            if landed.hostname == 'cas.guet.edu.cn':
                school_store.clear(username)
            return None
        if not _login_info(client):
            return None
        cookies = _guet_cookies(client)
        if not cookies:
            return None
        try:
            school_store.save(username, cookies, saved_at=saved_at)
        except OSError:
            logger.warning('school_session_store_failed user=%s', username)
        logger.info('school_session_resumed user=%s', username)
        return username, cookies, saved_at
    except (SchoolAuthError, httpx.HTTPError):
        return None
    finally:
        client.close()



# ── 服务端会话：给网页端查询用 ────────────────────────────────────────────────
#
# 每个项目会话的学校票据同时在内存和加密文件中保存，用于后台检查与重启恢复。
# 固定到期时间取项目会话到期时间，学校 cookie 仍由学校控制。
_sessions = {}


def _purge_sessions():
    now = time.time()
    for key in [k for k, value in _sessions.items() if value['expires'] <= now]:
        _sessions.pop(key, None)
        try:
            school_store.clear_session(key)
        except OSError:
            logger.warning('school_session_cleanup_failed')


def remember_session(session_token, cookies, username=None, *, expires_at=None):
    cookies = school_store.usable_cookies(cookies)
    if not cookies:
        return
    if expires_at is None:
        from database.db import Session, SessionLocal
        from security.auth import session_expiry

        with SessionLocal() as db:
            row = db.get(Session, session_token)
            if not row:
                return
            expires_at = session_expiry(row)
    expires = expires_at.replace(tzinfo=timezone.utc).timestamp()
    if expires <= time.time():
        return
    with _lock:
        _purge_sessions()
        value = {'cookies': cookies, 'expires': expires, 'username': (username or '').strip()}
        _sessions[session_token] = value
        try:
            school_store.save_session(session_token, value['username'], cookies, expires)
        except OSError:
            logger.warning('school_session_store_failed')


def _session(session_token):
    if not session_token:
        return None
    with _lock:
        _purge_sessions()
        value = _sessions.get(session_token)
        if value is None:
            try:
                value = school_store.load_session(session_token)
            except OSError:
                return None
            if value:
                _sessions[session_token] = value
        return value


def session_cookies(session_token):
    """按项目会话取尚有效的学校票据。"""
    value = _session(session_token)
    return (school_store.usable_cookies(value['cookies']) or None) if value else None


def clear_session(session_token):
    """撤销当前项目会话对应的学校票据并返回关联账号。"""
    with _lock:
        value = _sessions.pop(session_token, None)
        try:
            stored_username = school_store.clear_session(session_token)
        except OSError:
            logger.warning('school_session_cleanup_failed')
            stored_username = ''
    return (value or {}).get('username') or stored_username


def session_username(session_token):
    return (_session(session_token) or {}).get('username') or ''


def has_session(session_token):
    return session_cookies(session_token) is not None


def session_remaining(session_token):
    value = _session(session_token)
    if not value or not school_store.usable_cookies(value['cookies']):
        return None
    return max(0, int(value['expires'] - time.time()))
