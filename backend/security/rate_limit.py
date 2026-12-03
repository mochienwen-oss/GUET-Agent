"""Bounded login-attempt counters with a per-process fallback if Redis is unavailable."""
import hashlib
import logging
from threading import Lock
from time import monotonic

from core.config import settings
from core.errors import ApiError

_lock = Lock()
_local = {}
_client = None
_warned = False
WINDOW = 600


def _keys(request, account):
    host = request.client.host if request.client else 'unknown'
    digest = hashlib.sha256(account.strip().casefold().encode('utf-8')).hexdigest()
    source = hashlib.sha256(host.encode('utf-8')).hexdigest()
    return f'sai:login:account:{digest}', f'sai:login:source:{source}'


def _redis():
    global _client
    if not settings.redis_url:
        return None
    if _client is None:
        import redis
        _client = redis.Redis.from_url(settings.redis_url, socket_connect_timeout=0.3,
                                       socket_timeout=0.3, decode_responses=True)
    return _client


def _fallback(key, increment=False):
    now = monotonic()
    with _lock:
        for old in [k for k, v in _local.items() if v[1] <= now]:
            _local.pop(old, None)
        count, until = _local.get(key, (0, now + WINDOW))
        if increment:
            if len(_local) >= 10000 and key not in _local:
                _local.pop(next(iter(_local)))
            count += 1
            _local[key] = (count, until)
        return count


def _count(key, increment=False):
    global _warned
    try:
        client = _redis()
        if client is not None:
            if increment:
                return int(client.eval("local n=redis.call('INCR', KEYS[1]); if n==1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end; return n", 1, key, WINDOW))
            return int(client.get(key) or 0)
    except Exception:
        if not _warned:
            logging.getLogger(__name__).warning('login rate limit using per-process fallback')
            _warned = True
    return _fallback(key, increment)


def check_login(request, account):
    account_key, source_key = _keys(request, account)
    if _count(account_key) >= 10 or _count(source_key) >= 50:
        raise ApiError(429, '登录尝试过于频繁，请稍后重试')


def failed_login(request, account):
    for key in _keys(request, account):
        _count(key, increment=True)


def successful_login(request, account):
    account_key, _ = _keys(request, account)
    with _lock:
        _local.pop(account_key, None)
    try:
        client = _redis()
        if client is not None:
            client.delete(account_key)
    except Exception:
        pass


def check_challenge(request):
    _, source_key = _keys(request, '')
    if _count(source_key + ':challenge', increment=True) > 60:
        raise ApiError(429, '登录请求过于频繁，请稍后重试')


def check_campus_email(user_id):
    if _count(f'sai:email-manual:{user_id}', increment=True) > 3:
        raise ApiError(429, '校园邮件发送过于频繁，请稍后再试')


def check_test_email(user_id):
    if _count(f'sai:email-test:{user_id}', increment=True) > 3:
        raise ApiError(429, '测试邮件发送过于频繁，请稍后再试')
