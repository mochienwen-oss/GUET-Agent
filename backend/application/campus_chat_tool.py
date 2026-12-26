"""Desktop-only model tool boundary. An external provider is not configured by this preview."""
from copy import deepcopy
from datetime import date, datetime, timedelta
import json
import re
from secrets import token_hex
from typing import Literal
from unicodedata import category

from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from campus import classrooms
from core.errors import ApiError
from database.db import User
from notifications.mail import BEIJING
from security.auth import require_auth


CHAT_PATH = '/api/campus/chat'
ROUTES = {('POST', CHAT_PATH)}
TOOL_NAME = 'query_empty_classrooms'
ID_PATTERN = r'^call_[A-Za-z0-9_-]{1,48}$'
DATE_PATTERN = r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
SYSTEM_PROMPT = ('仅可在用户明确询问空教室时调用注册的只读工具。提取用户明确给出的学校、日期、节次、楼栋和教室。'
                 '没有必要日期时先问，不猜编号、不执行预约、不调用其他工具。使用北京时间。')


class Query(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    start_date: str = Field(pattern=DATE_PATTERN, description='北京时间起始日期 YYYY-MM-DD')
    end_date: str | None = Field(default=None, pattern=DATE_PATTERN, description='可选结束日期，区间不超过 7 天')
    campus: Literal['花江校区'] = '花江校区'
    weekdays: list[int] | None = Field(default=None, max_length=7, description='周一=1 到周日=7')
    units: list[int] | None = Field(default=None, min_length=1, max_length=12, description='学校节次编号 1–12')
    period: Literal['morning','noon','afternoon','evening'] | None = Field(default=None, description='不和节次同时使用')
    building: str | None = Field(default=None, min_length=1, max_length=80, description='学校楼栋名称，不是 ID')
    room: str | None = Field(default=None, min_length=1, max_length=80, description='教室名称或编号，有教室须有楼栋')
    room_type: Literal['普通','电教室','语音室','机房','实验室','专业实验室','基础实验室','实验场所','其他'] | None = None
    seats: int | None = Field(default=None, ge=0, le=1000)


class Turn(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    text: str = Field(min_length=1, max_length=400)


def _schema():
    return [{'type': 'function', 'function': {'name': TOOL_NAME,
        'description': '只读查询本人登录后的桂电花江校区空教室，返回真实教务结果；不预约、不写学校数据。',
        'parameters': Query.model_json_schema()}}]


def _site_name(text):
    if text is None:
        return None
    value = text.strip()
    if (not value or any(not (category(char)[0] in {'L','N'} or char in ' _-#（）()·') for char in value)):
        raise ApiError(422, 'invalid_classroom_tool_arguments')
    return value


def _distinct(values, upper):
    values = values or []
    if len(set(values)) != len(values) or any(not 1 <= n <= upper for n in values):
        raise ApiError(422, 'invalid_classroom_tool_arguments')
    return sorted(values)


def _normalize(raw):
    try:
        q = Query.model_validate(raw)
        start, end = date.fromisoformat(q.start_date), date.fromisoformat(q.end_date or q.start_date)
    except (ValidationError, ValueError, TypeError, OverflowError):
        raise ApiError(422, 'invalid_classroom_tool_arguments') from None
    duration = (end - start).days
    if not 0 <= duration <= 6 or not 2000 <= start.year <= end.year <= 2100:
        raise ApiError(422, 'invalid_classroom_tool_arguments')
    weekdays, units = _distinct(q.weekdays, 7), _distinct(q.units, 12)
    available = {(start + timedelta(days=n)).isoweekday() for n in range(duration+1)}
    if (weekdays and not set(weekdays).issubset(available)) or (q.period and units):
        raise ApiError(422, 'invalid_classroom_tool_arguments')
    building, room = _site_name(q.building), _site_name(q.room)
    if room and not building:
        raise ApiError(422, 'invalid_classroom_tool_arguments')
    return classrooms.FreeClassroomRequest(
        date=start, end_date=end, campusId=3, weekdays=weekdays, units=(units or None),
        period=q.period, building=building, room=room, room_type=q.room_type, seats=q.seats)


def _no_duplicate_keys(items):
    value = {}
    for key, entry in items:
        if key in value:
            raise ValueError('duplicate tool key')
        value[key] = entry
    return value


def strict_room_selection(original):
    """Only the desktop preview uses exact school-provided room names/codes."""
    def choose(items, name, kind):
        if kind != '教室':
            return original(items, name, kind)
        if not isinstance(items, list):
            raise ApiError(502, 'campus_tool_unavailable')
        value = name.strip().casefold()
        matches = [item for item in items if isinstance(item, dict) and any(
            isinstance(item.get(key), str) and item[key].strip().casefold() == value
            for key in ('nameZh','code'))]
        if len(matches) != 1 or matches[0].get('id') is None:
            raise ApiError(400, 'invalid_classroom_tool_arguments')
        return str(matches[0]['id'])
    return choose


def _parse_call(raw):
    if (not isinstance(raw, dict) or raw.get('type') != 'function' or not isinstance(raw.get('id'), str)
            or not re.fullmatch(ID_PATTERN, raw['id'])):
        raise ApiError(422, 'invalid_campus_tool_call')
    function = raw.get('function')
    if not isinstance(function, dict) or function.get('name') != TOOL_NAME:
        raise ApiError(422, 'invalid_campus_tool_call')
    args = function.get('arguments')
    if not isinstance(args, str) or len(args) > 2400:
        raise ApiError(422, 'invalid_classroom_tool_arguments')
    try:
        payload = json.loads(args, object_pairs_hook=_no_duplicate_keys, parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite')))
    except (ValueError, TypeError, RecursionError):
        raise ApiError(422, 'invalid_classroom_tool_arguments') from None
    return _normalize(payload)


def _text(value, maximum):
    return ''.join(ch for ch in value if category(ch)[0] != 'C' and category(ch) not in {'Zl','Zp'}).strip()[:maximum] if isinstance(value,str) else ''


def _card(response, query, synthetic, *, complete=False):
    if not isinstance(response, dict) or not isinstance(response.get('summary'), dict):
        raise ApiError(502, 'campus_tool_unavailable')
    summary = response['summary']
    total, entries = summary.get('total'), summary.get('buildings')
    if type(total) is not int or not 0 <= total <= 10000 or not isinstance(entries, list):
        raise ApiError(502, 'campus_tool_unavailable')
    units = response.get('units')
    if (not isinstance(units, list) or not units or len(units)>12
            or any(not isinstance(item,str) or not re.fullmatch(r'(?:[1-9]|1[0-2])',item) for item in units)):
        raise ApiError(502, 'campus_tool_unavailable')
    groups = []
    # Legacy presentation may be bounded; native observations must contain the full result.
    for group in (entries if complete else entries[:30]):
        if not isinstance(group, dict) or not isinstance(group.get('rooms'), list):
            raise ApiError(502, 'campus_tool_unavailable')
        title = _text(group.get('name'), 120)
        if not title:
            continue
        rooms = []
        for room in (group['rooms'] if complete else group['rooms'][:40]):
            if not isinstance(room,dict):
                continue
            code, label = _text(room.get('code'),100), _text(room.get('name'),120)
            if not code and not label:
                continue
            seats = room.get('seats')
            rooms.append({'code':code,'name':label,'type':_text(room.get('type'),80),
                          'seats':max(0,min(10000,seats)) if type(seats) is int else 0,
                          'remark':_text(room.get('remark'),200)})
        groups.append({'name':title,'rooms':rooms})
    returned = sum(len(row['rooms']) for row in groups)
    if returned > total or (complete and returned != total):
        raise ApiError(502, 'campus_tool_unavailable')
    return {'date':query.date.isoformat(),'units':units,'summary':{'total':total,'buildings':groups},
            'source':'synthetic' if synthetic else 'server',
            'query':{'end_date':query.end_date.isoformat(), 'weekdays':[str(n) for n in query.weekdays],
                     **{k:getattr(query,k) for k in ('building','room','room_type','seats') if getattr(query,k) is not None}}}


def run_turn(text, *, model, query_school, now, synthetic):
    if model is None:
        raise ApiError(503, 'campus_model_unavailable')
    if not isinstance(text, str) or any(category(ch)[0]=='C' and ch not in '\n\t' for ch in text):
        raise ApiError(422, 'invalid_request')
    text = text.strip()
    if not 1 <= len(text) <= 400:
        raise ApiError(422, 'invalid_request')
    # Only the current user-authored text and a static, public schema are passed
    # to the model. There is no account, history, school response, file, cookie,
    # network capability or data store in this interface.
    messages = [{'role':'system', 'content':SYSTEM_PROMPT + ' 今天：' + now.isoformat()},
                {'role':'user', 'content':text}]
    try:
        envelope = model.complete(messages=messages, tools=deepcopy(_schema()))
    except Exception:
        raise ApiError(503, 'campus_model_unavailable') from None
    choices = envelope.get('choices') if isinstance(envelope,dict) else None
    if not isinstance(choices,list) or len(choices)!=1 or not isinstance(choices[0],dict):
        raise ApiError(422, 'invalid_campus_tool_call')
    choice = choices[0]
    answer = choice.get('message')
    if not isinstance(answer,dict) or answer.get('role')!='assistant':
        raise ApiError(422, 'invalid_campus_tool_call')
    calls = answer.get('tool_calls')
    if choice.get('finish_reason') == 'stop' and (calls is None or calls == []):
        clean = _text(answer.get('content'),600)
        if not clean or 'function_call' in answer:
            raise ApiError(422, 'invalid_campus_tool_call')
        return {'kind':'message','text':clean,'simulation':synthetic}
    if (choice.get('finish_reason') != 'tool_calls' or not isinstance(calls,list) or len(calls)!=1
            or 'function_call' in answer):
        raise ApiError(422, 'invalid_campus_tool_call')
    query = _parse_call(calls[0])
    # No subsequent model round gets school results. The trusted card is sent
    # directly to this authenticated desktop chat. Untrusted model text is not
    # used to summarize or relabel the returned data.
    try:
        results = query_school(query)
    except ApiError as error:
        if error.status_code in (401,403,428):
            raise ApiError(428, 'school_session_expired') from None
        if error.status_code == 400:
            raise ApiError(422, 'invalid_classroom_tool_arguments') from None
        raise ApiError(502, 'campus_tool_unavailable') from None
    result = _card(results,query,synthetic)
    label = '合成教务结果，不表示真实空闲。' if synthetic else '教务查询结果，以学校实际信息为准。'
    return {'kind':'tool','tool':'empty_classroom','text':label,'result':result,'simulation':synthetic}


class FixtureModel:
    """Only used by the synthetic local runner; no classifier or model transport."""
    def __init__(self, today):
        next_day = (today+timedelta(days=1)).isoformat()
        self._answer = {
            '你好': '你好。这是合成模型验收，不会查询校园服务。',
            '查一下明天上午的空教室': {'start_date':next_day,'period':'morning'},
            '合成验收：参数越界': {'start_date':next_day,'units':[1, 99]},
            '合成验收：无结果': {'start_date':next_day,'period':'afternoon','building':'合成无结果楼'},
        }
    def complete(self, *, messages, tools):
        fixture = self._answer.get(messages[-1]['content'],'合成验收只支持固定测试问句，未发起查询。')
        if not isinstance(fixture,dict):
            return {'choices':[{'finish_reason':'stop','message':{'role':'assistant','content':fixture}}]}
        return {'choices':[{'finish_reason':'tool_calls','message':{'role':'assistant','content':None,
            'tool_calls':[{'id':'call_'+token_hex(6),'type':'function','function':
                {'name':tools[0]['function']['name'],'arguments':json.dumps(fixture,ensure_ascii=False)}}]}}]}


def _fixture_rooms(q):
    units = q.units or classrooms.PERIOD_UNITS.get(q.period, range(1,13))
    rows = [] if (q.building and q.building!='合成教学楼') or (q.room and q.room!='A101') or (q.seats or 0)>60 else [
        {'name':'合成教学楼','rooms':[{'code':'fixture-101','name':'合成空教室','type':'普通','seats':60,'remark':''}]}]
    return {'units':[str(n) for n in units], 'summary':{'total':len(rows),'buildings':rows}}


def register(app, *, synthetic, school_token):
    @app.post(CHAT_PATH)
    def chat(body: Turn, request: Request, user: User = Depends(require_auth)):
        token=school_token(request,user)
        now=datetime.now(BEIJING).date()
        # No production SMTP/RAG/model adapter, credentials, or code via the
        # renderer. Adding a real provider is a separate authorized deployment.
        model=FixtureModel(now) if synthetic else None
        return run_turn(body.text, model=model,
                        query_school=_fixture_rooms if synthetic else lambda q:classrooms.query_free_classrooms(q,token),
                        now=now,synthetic=synthetic)
