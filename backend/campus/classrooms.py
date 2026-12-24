# -*- coding: utf-8 -*-
"""网页端的空教室查询。

由后端代发学校请求（用户本机不持有学校会话）。查询本身是纯 HTTP JSON 接口
（`/student/ws/room-borrow/free-list`），不涉及任何 DOM 解析。

前提：用户必须先在网页端完成一次学校账号登录。登录成功后会话会留在服务端
（`security/school_auth.remember_session`），这里按项目登录会话取用。

安全边界：
· 会话只存内存、按登录会话隔离、最长 24 小时过期，不进数据库也不落日志；
· 教务侧一旦把我们踢回登录页（302/401），立即清掉当前学校会话并返回 428，
  而不是拿一个已经失效的会话反复重试。
"""
from __future__ import annotations


import httpx
from fastapi import APIRouter, Depends, Request
from campus.schemas import FreeClassroomRequest

from core.errors import ApiError
from database.db import User
from security import school_auth
from security.auth import require_auth

router = APIRouter()

BASE = 'https://bkjwtest.guet.edu.cn'
FREE_LIST = BASE + '/student/ws/room-borrow/free-list'
TIMEOUT = 20.0

# 时段 → 节次。映射放在服务端：前端只传「上午/下午」这样的词，不用各自维护一份表。
PERIOD_UNITS = {
    'morning': [1, 2, 3, 4],
    'noon': [5],
    'afternoon': [6, 7, 8, 9],
    'evening': [10, 11, 12],
}

# 与已抓包确认的桌面查询接口保持一致。
ROOM_TYPES = {'普通': 1, '电教室': 2, '语音室': 3, '机房': 4, '实验室': 5,
              '专业实验室': 21, '基础实验室': 22, '实验场所': 23, '其他': 24}


def _cookie_jar(cookies):
    jar = httpx.Cookies()
    for cookie in cookies:
        domain = (cookie.get('domain') or '').lstrip('.') or 'bkjwtest.guet.edu.cn'
        jar.set(cookie['name'], cookie['value'], domain=domain,
                path=cookie.get('path') or '/')
    return jar


def _summarize(rooms):
    """把教务的 roomList 收敛成前端要的结构：按楼栋分组 + 计数。

    字段名来自真实抓包（2026-10-31，308 间）：
      room.nameZh / room.code / room.seats / room.remark
      room.building.nameZh / room.roomType.nameZh
    """
    grouped = {}
    for room in rooms:
        if not isinstance(room, dict):
            continue
        building = room.get('building') or {}
        name = str(building.get('nameZh') or '未标注楼栋').strip()
        room_type = (room.get('roomType') or {}).get('nameZh') or ''
        grouped.setdefault(name, []).append({
            'code': str(room.get('code') or room.get('nameZh') or ''),
            'name': str(room.get('nameZh') or ''),
            'type': str(room_type),
            'seats': int(room.get('seatsForLesson') or room.get('seats') or 0),
            'remark': str(room.get('remark') or '').strip(),
        })
    buildings = [{'name': name, 'rooms': sorted(items, key=lambda item: item['code'])}
                 for name, items in sorted(grouped.items())]
    return {'total': sum(len(building['rooms']) for building in buildings),
            'buildings': buildings}


@router.post('/campus/free-classroom')
def free_classroom(body: FreeClassroomRequest, request: Request, user: User = Depends(require_auth)):
    return query_free_classrooms(body, request.state.sai_session_token)


def _school_json(client, method, url, session_token, **kwargs):
    try:
        response = client.request(method, url, **kwargs)
    except httpx.HTTPError:
        raise ApiError(503, '暂时无法连接教务系统，请稍后重试')
    if response.status_code in (301, 302, 303, 307, 308, 401):
        school_auth.clear_session(session_token)
        raise ApiError(428, '学校会话已过期，请重新使用学校账号登录 SAI 后查询')
    if response.status_code != 200:
        raise ApiError(502, '教务系统返回异常（%d）' % response.status_code)
    try:
        return response.json()
    except ValueError:
        school_auth.clear_session(session_token)
        raise ApiError(428, '学校会话已失效，请重新使用学校账号登录 SAI 后查询')


def _select_school_item(items, name, kind):
    if not isinstance(items, list):
        raise ApiError(502, f'学校未返回有效的{kind}列表')
    value = str(name).strip().casefold()
    valid = [item for item in items if isinstance(item, dict)]
    exact = [item for item in valid if any(str(item.get(key) or '').strip().casefold() == value
                                          for key in ('nameZh', 'code', 'id'))]
    matches = exact or [item for item in valid if value in str(item.get('nameZh') or '').casefold()]
    if len(matches) != 1:
        raise ApiError(400, f'{kind}名称不唯一，请提供完整名称' if matches else f'未找到指定{kind}，请核对名称')
    if matches[0].get('id') is None:
        raise ApiError(502, f'学校返回的{kind}缺少标识')
    return str(matches[0]['id'])


def query_free_classrooms(body: FreeClassroomRequest, session_token: str):
    """网页入口与 Agent 共用的真实查询；凭据只从已认证请求上下文取得。"""
    cookies = school_auth.session_cookies(session_token)
    if not cookies:
        raise ApiError(428, '学校会话不可用，请重新使用学校账号登录 SAI 后查询')

    # 相同会话+相同条件的重复查询短缓存（60s），降低教务接口压力；无 Redis 自动降级。
    import hashlib
    from core import redis_cache
    cache_key = "campus:free:%s" % hashlib.sha256(
        (session_token + body.model_dump_json()).encode("utf-8")).hexdigest()[:24]
    cached = redis_cache.cache_get(cache_key)
    if cached is not None:
        return cached

    date = body.date.isoformat()
    if body.period and body.period not in PERIOD_UNITS:
        raise ApiError(400, '查询时段无效')
    units = body.units or PERIOD_UNITS.get(body.period or '', list(range(1, 13)))
    if not units or any(unit < 1 or unit > 12 for unit in units):
        raise ApiError(400, '查询节次无效')
    if body.end_date and body.end_date < body.date:
        raise ApiError(400, '结束日期不得早于起始日期')
    if any(day < 1 or day > 7 for day in body.weekdays):
        raise ApiError(400, '查询星期无效')
    if body.room_type and body.room_type not in ROOM_TYPES:
        raise ApiError(400, '无法识别教室类型，请使用学校页面上的类型名称')

    payload = {
        'buildingId': body.buildingId or '',
        'campusId': body.campusId,
        'roomId': body.roomId or '',
        'dateTimeSegmentCmd': {
            'startDateTime': date, 'endDateTime': body.end_date.isoformat() if body.end_date else date,
            'startTime': '', 'endTime': '', 'weekdays': [str(day) for day in body.weekdays], 'units': units,
        },
        'seatsForLessonGte': str(body.seats or ''),
        'hasDataPermission': False,
    }

    with httpx.Client(cookies=_cookie_jar(cookies), timeout=TIMEOUT,
                      follow_redirects=False, headers={'Content-Type': 'application/json',
                                                       'Accept': 'application/json'}) as client:
        def verified_id(items, identifier, kind):
            if not isinstance(items,list):
                raise ApiError(502,f'学校未返回有效的{kind}列表')
            if len([v for v in items if isinstance(v,dict) and str(v.get('id'))==str(identifier)])!=1:
                raise ApiError(400,f'学校列表中没有该{kind}标识')
            return str(identifier)

        if body.building or body.buildingId:
            buildings = _school_json(client, 'GET', BASE + '/student/ws/room/get-buildings', session_token,
                                    params={'campusId': body.campusId, 'hasDataPermission': 'false'})
            chosen = _select_school_item(buildings, body.building, '教学楼') if body.building else None
            if body.buildingId:
                school_id = verified_id(buildings,body.buildingId,'教学楼')
                if chosen and chosen != school_id:
                    raise ApiError(400,'教学楼名称与标识不一致')
                chosen=school_id
            payload['buildingId']=chosen
        if body.room or body.roomId:
            if not payload['buildingId']:
                raise ApiError(400, '指定教室时请一并说明教学楼')
            rooms = _school_json(client, 'GET', BASE + '/student/ws/room/get-rooms', session_token,
                                params={'buildingId': payload['buildingId'], 'hasDataPermission': 'false'})
            chosen = _select_school_item(rooms, body.room, '教室') if body.room else None
            if body.roomId:
                school_id=verified_id(rooms,body.roomId,'教室')
                if chosen and chosen!=school_id:
                    raise ApiError(400,'教室名称与标识不一致')
                chosen=school_id
            payload['roomId']=chosen
        if body.room_type:
            payload['roomType'] = ROOM_TYPES[body.room_type]
        data = _school_json(client, 'POST', FREE_LIST, session_token, json=payload)

    rooms = data.get('roomList') if isinstance(data, dict) else None
    if not isinstance(rooms, list):
        raise ApiError(502, '教务系统返回的数据无法识别')

    result = {'date': date, 'end_date': payload['dateTimeSegmentCmd']['endDateTime'],
              'weekdays': payload['dateTimeSegmentCmd']['weekdays'], 'units': [str(unit) for unit in units],
              'summary': _summarize(rooms), 'source': 'server'}
    redis_cache.cache_set(cache_key, result, 60)
    return result


@router.get('/campus/session-state')
def session_state(request: Request, user: User = Depends(require_auth)):
    """网页端用来判断「还要不要先登录学校账号」，避免用户白问一次。

    expires_in 是服务端学校会话的剩余秒数，供界面倒计时；没有会话时为 null。
    """
    token = request.state.sai_session_token
    return {'has_session': school_auth.has_session(token),
            'expires_in': school_auth.session_remaining(token)}
