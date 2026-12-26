"""Local-only desktop preview: original, verified school auth and personal timetable."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, ExitStack
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
import re
import unicodedata
from unittest.mock import patch
from urllib.parse import urlsplit

import httpx
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from application import campus_extra, campus_chat_tool, campus_desktop_auth, campus_memory, campus_desktop_profile, campus_guest_chat, campus_parity
from campus import classrooms, schedule
from campus.portal import tronclass
from core.errors import ApiError
from database.db import Base, Session as DbSession, User, engine
from notifications.campus import extract_exam_events
from notifications.mail import BEIJING, local_time, utcnow
from security import routes, school_auth, school_store
from security.auth import COOKIE_NAME, require_auth

_HOSTS = frozenset({'cas.guet.edu.cn', 'bkjwtest.guet.edu.cn'})
_MAX_INPUT = 8192
_SCHEDULE = '/api/campus/course-table'
_ALLOWED = (campus_desktop_auth.ROUTES | {('GET', '/api/health'), ('GET', _SCHEDULE), ('POST', _SCHEDULE + '/sync')}
            | campus_parity.PARITY_ROUTES | campus_desktop_profile.ROUTES | campus_chat_tool.ROUTES)


class TermSelection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    semesterId: int | None = Field(default=None, strict=True, ge=1, le=2147483647)


class OfficialSchoolClient(httpx.Client):
    """Original school handlers select URLs; this boundary verifies each actual hop."""
    def __init__(self, *args, **kwargs):
        kwargs.update(trust_env=False, verify=True)
        super().__init__(*args, **kwargs)

    def send(self, request, *args, **kwargs):
        target = urlsplit(str(request.url))
        if (target.scheme != 'https' or target.hostname not in _HOSTS or
                target.username or target.password or target.port not in (None, 443)):
            raise httpx.RequestError('invalid_school_origin')
        kwargs['follow_redirects'] = False
        return super().send(request, *args, **kwargs)


class OfficialHttpx:
    def __init__(self, synthetic=False):
        self.Client = self._deny_synthetic if synthetic else OfficialSchoolClient

    @staticmethod
    def _deny_synthetic(*args, **kwargs):
        raise httpx.RequestError('synthetic_school_has_no_network')

    def __getattr__(self, name):
        return getattr(httpx, name)


def _text(value, limit):
    if not isinstance(value, str):
        return ''
    return ''.join(c for c in value if not unicodedata.category(c).startswith('C')).strip()[:limit]


def _list(value, maximum):
    return value[:maximum] if isinstance(value, list) else []


def _integer(value, low, high):
    return value if type(value) is int and low <= value <= high else None


def _time(value):
    value = _text(value, 16)
    return value[:5] if re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?', value) else ''


def _teacher_names(value):
    names = []
    for raw in _list(value, 16):
        if not isinstance(raw, str) or not 1 <= len(raw.strip()) <= 60:
            continue
        name = raw.strip()
        if (name not in names and any(c.isalpha() for c in name)
                and all(c.isalpha() or unicodedata.category(c).startswith('M')
                        or c in " ·・.'’-‐-" for c in name)):
            names.append(name)
    return names


def _credits(value):
    if not isinstance(value, (str, float, int)) or isinstance(value, bool):
        return None
    value = str(value).strip()
    if not re.fullmatch(r'[0-9]{1,2}(?:\.[0-9]{1,3})?', value):
        return None
    amount = float(value)
    return amount if 0 <= amount <= 60 else None


def _dates(item):
    first, last = item.get('startDate'), item.get('endDate')
    if not all(isinstance(x, str) and re.fullmatch(r'\d{4}-\d\d-\d\d', x) for x in (first, last)):
        return None, None
    try:
        return (first, last) if date.fromisoformat(first) <= date.fromisoformat(last) else (None, None)
    except ValueError:
        return None, None


def table_wire(raw, *, verify_current=False):
    """Allowlist presentation fields; discard student and teacher identifiers."""
    if not isinstance(raw, dict):
        raise ApiError(502, 'invalid_school_schedule')
    semester = raw.get('semester')
    semester = semester if isinstance(semester, dict) else {}
    start_date, end_date = _dates(semester)
    if verify_current:
        from notifications.mail import BEIJING
        today = datetime.now(BEIJING).date().isoformat()
        if not start_date or not end_date or not start_date <= today <= end_date:
            raise ApiError(502, 'current_semester_unverified')
    activities = []
    for entry in _list(raw.get('activities'), 350):
        if not isinstance(entry, dict):
            continue
        day = _integer(entry.get('weekday'), 1, 7)
        name = _text(entry.get('courseName'), 120)
        if day is None or not name:
            continue
        start = _integer(entry.get('startUnit'), 1, 30)
        end = _integer(entry.get('endUnit'), start or 1, 30)
        activities.append({
            'courseName': name, 'weekday': day, 'startTime': _time(entry.get('startTime')),
            'endTime': _time(entry.get('endTime')), 'startUnit': start, 'endUnit': end,
            'room': _text(entry.get('room'), 100), 'weeksStr': _text(entry.get('weeksStr'), 100),
            'teachers': _teacher_names(entry.get('teachers')), 'courseType': _text(entry.get('courseType'), 60),
            'building': _text(entry.get('building'), 100), 'campus': _text(entry.get('campus'), 100),
            'roomDescribe': _text(entry.get('roomDescribe'), 160), 'credits': _credits(entry.get('credits')),
            'weekIndexes': sorted({n for n in _list(entry.get('weekIndexes'), 60) if _integer(n, 1, 60)}),
            'isExam': entry.get('isExam') is True,
        })
    # Upstream emits an aware ISO datetime. Reject anything else rather than reflecting data.
    synced_at = _text(raw.get('synced_at'), 45)
    try:
        synced = datetime.fromisoformat(synced_at)
        synced_at = synced_at if synced.tzinfo else None
    except ValueError:
        synced_at = None
    terms = []
    for option in _list(raw.get('semesters'), 50):
        if not isinstance(option, dict):
            continue
        key = _integer(option.get('id'), 1, 2147483647)
        name = _text(option.get('nameZh'), 120)
        if key and name and all(item['id'] != key for item in terms):
            a, b = _dates(option)
            terms.append({'id': key, 'name': name, 'startDate': a, 'endDate': b})
    units = {}
    for unit in _list(raw.get('layout'), 30):
        if not isinstance(unit, dict):
            continue
        number = _integer(unit.get('indexNo'), 1, 30)
        name = _text(unit.get('nameZh'), 40)
        if number and name:
            # School layout presently supplies labels/index only. Missing times remain unknown.
            units.setdefault(number, {'indexNo': number, 'nameZh': name,
                                       'startTime': _time(unit.get('startTime')), 'endTime': _time(unit.get('endTime'))})
    return {
        'semester': _text(semester.get('nameZh'), 120) or None, 'syncedAt': synced_at,
        'termStartDate': start_date, 'termEndDate': end_date,
        'semesterId': _integer(semester.get('id'), 1, 2147483647), 'semesters': terms,
        'activities': activities, 'units': [units[n] for n in sorted(units)],
        'courseRemarks': [{'courseName': name, 'remark': remark}
                          for row in _list(raw.get('courseRemarks'), 30) if isinstance(row, dict)
                          if (name := _text(row.get('courseName'), 120)) and (remark := _text(row.get('remark'), 200))],
        'warnings': [s for line in _list(raw.get('warnings'), 12) if (s := _text(line, 180))],
        'unplaced': [{'name': name} for row in _list(raw.get('unplaced'), 80) if isinstance(row, dict)
                     if (name := _text(row.get('name'), 120))],
    }


def course_observation(result):
    if result.get('status') != 'success':
        return {'status':result.get('status','error'), 'error': {
            'code':result.get('error',{}).get('code','school_query_failed')}}
    raw = result['data']
    wire = table_wire(raw)
    # Use the same allowlisted presentation fields, retaining the original
    # course-date projections instead of rebuilding dates or reporting a count.
    rows = []
    for row in _list(raw.get('activities'),350):
        if not isinstance(row,dict):
            raise ApiError(502,'invalid_school_schedule')
        clean = table_wire({'activities':[row]})['activities']
        if not clean:
            raise ApiError(502,'invalid_school_schedule')
        item = clean[0]
        if 'dates' in row:
            try:
                item['dates'] = [date.fromisoformat(d).isoformat() for d in row['dates']]
            except (ValueError,TypeError):
                raise ApiError(502,'invalid_school_schedule') from None
        if row.get('date_filter_unknown') is True:
            item['date_filter_unknown'] = True
        rows.append(item)
    data = {'semester': {'id':wire['semesterId'], 'nameZh':wire['semester'],
                         'startDate':wire['termStartDate'],'endDate':wire['termEndDate']},
            'semesters':wire['semesters'],'activities':rows,'layout':wire['units'],
            'courseRemarks':wire['courseRemarks'],'unplaced':wire['unplaced'],
            'synced_at':wire['syncedAt'],'warnings':wire['warnings'],
            'source':raw.get('source')}
    if len(raw.get('activities') or []) > len(rows):
        data['warnings'].append('部分活动未展示；请勿据此断言完整性。')
    if 'date_range' in raw:
        data['date_range'] = raw['date_range']
    for key in ('warning','scope_note'):
        if (note := _text(raw.get(key),200)):
            data[key] = note
    return {'status':'success','data':data}


def _synthetic_table(term=None):
    from notifications.mail import BEIJING
    today = datetime.now(BEIJING)
    monday = today.date() - timedelta(days=today.weekday())
    terms = [
        {'id': 1, 'nameZh': '合成测试学期', 'startDate': (monday - timedelta(weeks=3)).isoformat(),
         'endDate': (monday + timedelta(weeks=13, days=6)).isoformat()},
        {'id': 2, 'nameZh': '合成往期学期', 'startDate': (monday - timedelta(weeks=24)).isoformat(),
         'endDate': (monday - timedelta(weeks=8, days=1)).isoformat()},
    ]
    return {
        'semester': terms[1] if term == 2 else terms[0], 'semesters': terms, 'synced_at': today.isoformat(),
        'activities': [{'courseName': '合成课程', 'weekday': 1, 'startUnit': 1, 'endUnit': 2,
                        'startTime': '08:00', 'endTime': '09:35', 'room': '合成教室',
                        'teachers': ['合成教师', 'synthetic@example.invalid', '000111222', '合成教师'],
                        'courseType': '合成课程类型', 'building': '合成教学楼', 'campus': '合成校区',
                        'roomDescribe': '合成教室说明', 'credits': '2.5',
                        'weeksStr': '1-16周', 'weekIndexes': list(range(1, 17)), 'isExam': False}],
        'layout': [{'indexNo': 1, 'nameZh': '第一节', 'startTime': '08:00', 'endTime': '08:45'},
                   {'indexNo': 2, 'nameZh': '第二节', 'startTime': '08:50', 'endTime': '09:35'},
                   {'indexNo': 3, 'nameZh': '第三节'}],
        'courseRemarks': [{'courseName': '合成课程', 'remark': '合成校园考试时间待确认'}],
        'warnings': [], 'unplaced': [{'name': '合成未排课课程'}],
    }


def create_app(origin, *, synthetic=False, audit=None, challenge_seconds=120, full_profile=None):
    try:
        mode = 'synthetic-school' if synthetic else 'real-school'
        if school_auth.CAS != 'https://cas.guet.edu.cn/authserver' or school_auth.SERVICE != (
                'https://bkjwtest.guet.edu.cn/student/sso/login') or not (
                    schedule.BASE == classrooms.BASE == 'https://bkjwtest.guet.edu.cn'):
            raise RuntimeError('unexpected_official_school_configuration')
        tables, raw_tables = {}, {}
        serial_request = asyncio.Lock()
        portal = campus_parity.Portal(synthetic=synthetic)
    except Exception as error:
        raise RuntimeError('invalid_local_preview_configuration') from error

    def short_session(token):
        return sha256(token.encode('ascii')).digest()

    def token_for_school(request, user):
        if user.role != 'user' or user.auth_source != 'school':
            raise ApiError(403, 'school_student_required')
        token = request.state.sai_session_token
        if not synthetic and not school_auth.has_session(token):
            tables.pop(short_session(token), None)
            raw_tables.pop(short_session(token), None)
            raise ApiError(428, 'school_session_expired')
        return token

    @asynccontextmanager
    async def lifespan(_app):
        with ExitStack() as stack:
            # The original auth state machine and validation stay intact; only ticket storage is off.
            for name in ('save', 'load', 'clear', 'save_session', 'load_session', 'clear_session'):
                noop = (lambda *a, **kw: '') if name == 'clear_session' else (lambda *a, **kw: None)
                stack.enter_context(patch.object(school_store, name, noop))
            if synthetic:
                from application.campus_local import SyntheticCAS
                fixture = SyntheticCAS(challenge_seconds)
                for name, handler in {
                    'begin': fixture.begin, 'finish': fixture.finish, 'send_reauth_code': fixture.send,
                    'continue_reauth': fixture.continue_reauth, 'cancel_challenge': fixture.cancel,
                    'clear_challenges': fixture.clear, 'remember_session': lambda *a, **kw: None,
                    'clear_session': lambda _token: '',
                }.items():
                    stack.enter_context(patch.object(school_auth, name, handler))
            for module in (school_auth, schedule, classrooms):
                stack.enter_context(patch.object(module, 'httpx', OfficialHttpx(synthetic)))
            stack.enter_context(patch.object(classrooms, '_select_school_item',
                campus_chat_tool.strict_room_selection(classrooms._select_school_item)))
            stack.enter_context(patch.object(tronclass, 'httpx', portal))
            stack.enter_context(patch.object(tronclass, 'session_cookies', portal.session_cookies))
            local_tables = [User.__table__, DbSession.__table__, campus_desktop_profile.SchoolLoginStamp.__table__]
            if full_profile is not None:
                from database.db import AgentRun, AgentCall, AgentBudgetDay, AgentBudgetReservation, Conversation, Message, ChatFile, _migrate_budget
                from application import campus_artifacts
                local_tables.append(ChatFile.__table__)
                campus_artifacts.scope(stack,full_profile.state_dir)
                from agent.runtime.tools import results as tool_results
                stack.enter_context(patch.object(tool_results,"ROOT",full_profile.state_dir/"tool_results"))
                local_tables.extend([Conversation.__table__, Message.__table__, AgentRun.__table__, AgentCall.__table__,
                    AgentBudgetDay.__table__, AgentBudgetReservation.__table__, campus_memory.Memory.__table__])
                if not synthetic:
                    from notifications.models import (EmailNotificationPreference,EmailNotificationDelivery,
                        EmailNotificationEvent,EmailNotificationDailyCheck)
                    local_tables.extend(t.__table__ for t in (EmailNotificationPreference,EmailNotificationDelivery,
                        EmailNotificationEvent,EmailNotificationDailyCheck))
                full_profile.scope(stack, synthetic_rooms=campus_chat_tool._fixture_rooms,
                                   synthetic_table=_synthetic_table)
            Base.metadata.create_all(engine, tables=local_tables)
            if full_profile is not None:_migrate_budget()
            mail_worker=None
            if full_profile and not synthetic:
                from notifications import mail
                if mail.configured():
                    from notifications.service import run_worker
                    mail_worker=asyncio.create_task(run_worker())
            try:
                yield
            finally:
                if mail_worker:
                    mail_worker.cancel()
                    await asyncio.gather(mail_worker,return_exceptions=True)
                school_auth.clear_challenges()
                tables.clear()
                raw_tables.clear()
                portal.clear()
                engine.dispose()

    app = FastAPI(lifespan=lifespan, debug=False, docs_url=None, redoc_url=None, openapi_url=None)
    campus_desktop_auth.register(app, challenge_seconds if synthetic else school_auth.TTL)
    app.state.desktop_full = full_profile
    if full_profile is not None:
        from application import campus_artifacts
        app.include_router(campus_artifacts.router,prefix='/api')
        campus_guest_chat.register(app)
        campus_memory.register(app, token_for_school)
    app.state.desktop_school_token = token_for_school

    def problem(status, code):
        return JSONResponse({'error': code}, status_code=status, headers={'Cache-Control': 'no-store'})

    @app.exception_handler(ApiError)
    async def api_error(_request, error):
        # The original local routes supply sanitized fixed error strings, not upstream bodies.
        return problem(error.status_code, error.message)

    @app.exception_handler(RequestValidationError)
    async def input_error(_request, _error):
        return problem(422, 'invalid_request')

    @app.middleware('http')
    async def local_only(request: Request, call_next):
        method_path = request.method, request.url.path
        guest_request = full_profile is not None and method_path in campus_guest_chat.METHOD_PATHS
        fetch_site = request.headers.get('sec-fetch-site')
        source = request.headers.get('origin')
        if (not request.client or request.client.host != '127.0.0.1' or request.scope['scheme'] != 'https'
                or request.headers.get('host') != origin.removeprefix('https://')
                or source not in (None, origin) or fetch_site in ('cross-site', 'same-site')):
            return problem(403, 'loopback_https_only')
        if full_profile is not None and method_path[1] == campus_chat_tool.CHAT_PATH:
            return problem(404, 'not_found')
        if not guest_request and method_path not in _ALLOWED and not (full_profile and (
                method_path in campus_parity.FULL_ROUTES or full_profile.allows(*method_path))):
            return problem(404, 'not_found')
        if request.url.query:
            permitted = {("GET","/api/portal/notifications"):{"limit"},("GET","/api/portal/bulletins"):{"page","page_size"}}
            params = request.query_params.multi_items()
            # Conversation pagination is opt-in and limited to its existing owned endpoint.
            history = (request.method == 'GET' and
                       re.fullmatch(r'/api/conversations/[1-9][0-9]{0,14}/messages', request.url.path))
            allowed = ({'limit', 'before_id'} if history else permitted.get(method_path,set()))
            if (not full_profile or not params or not all(k in allowed and
                re.fullmatch(r'[0-9]{1,15}' if history and k == 'before_id' else r'[0-9]{1,5}',v)
                for k,v in params) or len({k for k,_ in params})!=len(params)):
                return problem(400,'invalid_request')
        if request.method in ('POST', 'PATCH', 'PUT'):
            body = bytearray()
            max_input = campus_guest_chat.MAX_BODY if guest_request else _MAX_INPUT
            from application import campus_artifacts
            if method_path==('PUT','/api/campus/profile/avatar'):max_input=270336
            elif full_profile is not None and campus_artifacts.allows(*method_path):
                max_input=(
                    21*1024*1024 if request.url.path.endswith('/files') else
                    1024*1024 if request.url.path.endswith('/documents') else
                    16384)
            async for chunk in request.stream():
                if len(body) + len(chunk) > max_input:
                    return problem(413, 'request_too_large')
                body.extend(chunk)
            request._body = bytes(body)
        if guest_request:
            # Guest retrieval has its own lease and does not block signed-in operations.
            response = await call_next(request)
            response.headers['Cache-Control'] = 'no-store'
            response.headers['X-Content-Type-Options'] = 'nosniff'
            if synthetic and audit:
                audit(*method_path, response.status_code)
            return response
        try:
            async with serial_request:
                response = await call_next(request)
                token = getattr(request.state, 'sai_session_token', None)
                if response.status_code in (401, 428) and not token:
                    token = request.cookies.get(COOKIE_NAME)
                if (method_path[1] == '/api/auth/logout' or response.status_code == 401 or
                        (response.status_code == 428 and method_path not in (campus_parity.PORTAL_ROUTES | campus_parity.FULL_PORTAL))) and (
                        isinstance(token, str) and re.fullmatch(r'[0-9a-f]{64}', token)):
                    tables.pop(short_session(token), None)
                    raw_tables.pop(short_session(token), None)
                    portal.clear(token)
                    clear_parity(token)
                if method_path[1] in (campus_desktop_auth.LOGIN, campus_desktop_auth.CONTINUE) and response.headers.get('set-cookie'):
                    tables.clear()
                    raw_tables.clear()
                    portal.clear()
                    clear_parity()
        except Exception:
            response = problem(500, 'local_preview_failed')
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        if synthetic and audit:
            audit(*method_path, response.status_code)
        return response

    @app.get('/api/health')
    def health():
        if full_profile is not None:
            return {'status': 'ok'}
        return {'status': 'ok', 'service': 'guet-campus-mfa-086-preview', 'mode': mode,
                'rag': False, 'school_auth': True, 'schedule': True}

    @app.get(_SCHEDULE)
    def read_table(request: Request, user: User = Depends(require_auth)):
        token = token_for_school(request, user)
        return {'table': tables.get(short_session(token))}

    def refresh_owned_table(user, token, term):
        prior = tables.get(short_session(token)) or {}
        if term is not None and all(option['id'] != term for option in prior.get('semesters', ())):
            raise ApiError(400, 'invalid_school_semester')
        raw = (_synthetic_table(term) if synthetic
               else schedule.synchronize_course_table(user.id, token, term, persist=False))
        result = table_wire(raw, verify_current=term is None)
        owned=short_session(token)
        tables[short_session(token)] = result
        raw_tables[short_session(token)] = raw
        return raw, result

    @app.post(_SCHEDULE + '/sync')
    def sync_table(request: Request, body: TermSelection | None = None, user: User = Depends(require_auth)):
        token = token_for_school(request, user)
        _, result = refresh_owned_table(user, token, body.semesterId if body else None)
        return {'table': result}

    def chat_course(request, user, conversation_id, arguments):
        from agent.runtime.context import RuntimeContext
        from campus.tool import get_course_table

        token = token_for_school(request, user)
        runtime = RuntimeContext(user_id=user.id, conversation_id=conversation_id,
                                 session_token=token, school_course_read_only=True)
        result = get_course_table(
            runtime, **arguments, load_table=lambda _owner: raw_tables.get(short_session(token)),
            sync_table=lambda _owner, _session, term, **_kw: refresh_owned_table(user, token, term)[0])
        token_for_school(request, user)
        return result

    app.state.desktop_chat_course = chat_course

    def cached_exams(token, now=None):
        # Derive upcoming events from the authenticated session's existing raw
        # timetable at read time. A completed exam must not survive the cache.
        raw = raw_tables.get(short_session(token))
        if raw is None:
            return None
        try:
            return [{key: _text(row.get(key), 180)
                     for key in ('title', 'detail', 'course', 'when', 'due', 'url')}
                    for row in extract_exam_events(raw, now if now is not None else utcnow())]
        except (TypeError, ValueError, OverflowError):
            return None

    clear_parity = campus_parity.register(app, portal, synthetic=synthetic,
                                          school_token=token_for_school, text=_text,
                                          exams=cached_exams,full=bool(full_profile))
    if full_profile:
        def current_exams(request,user):
            token=token_for_school(request,user)
            owned=short_session(token)
            now=utcnow()
            today=local_time(now).date().isoformat()
            table=tables.get(owned) or {}
            events=cached_exams(token,now) if (table.get('termStartDate') and table.get('termEndDate')
                    and table['termStartDate']<=today<=table['termEndDate']) else None
            if events is None:
                refresh_owned_table(user,token,None)
                events=cached_exams(token,utcnow())
            token_for_school(request,user)
            return events

        @app.get('/api/campus/exams')
        def exam_list(request:Request,user:User=Depends(require_auth)):
            return campus_extra.exam_view(current_exams(request,user))

        def extra(request,user,tool,args):
            token=token_for_school(request,user)
            result=campus_extra.perform(tool,args,synthetic=synthetic,
                rooms=lambda q:classrooms.query_free_classrooms(q,token),exams=lambda:current_exams(request,user),
                settings=lambda:app.state.desktop_mail_settings(request,user),
                preview=lambda src:app.state.desktop_mail_preview(request,user,src))
            token_for_school(request,user)
            return result
        app.state.desktop_campus_extra=extra
    def native_tool(request, user, conversation_id, tool, args):
        # This is an adapter for the existing authenticated campus services, not a second planner.
        token = token_for_school(request, user)
        if tool == 'get_course_table':
            result = chat_course(request, user, conversation_id, args)
            result = course_observation(result)
        elif tool == 'free_classrooms':
            query = classrooms.FreeClassroomRequest.model_validate(args)
            query = query.model_copy(update={'end_date': query.end_date or query.date})
            raw = classrooms.query_free_classrooms(query, token)
            card = campus_chat_tool._card(raw, query, synthetic, complete=True)
            if (raw.get('date') != query.date.isoformat() or raw.get('end_date') != query.end_date.isoformat()
                    or sorted(raw.get('weekdays') or []) != sorted(map(str, query.weekdays))
                    or set(card['units']) != set(map(str, query.units or classrooms.PERIOD_UNITS.get(query.period or '', range(1,13))))):
                raise ApiError(502, 'classroom_scope_unverified')
            # Keep total/detail counts outside data so the existing result_ref
            # envelope retains them even when the full list needs pagination.
            result = {'status':'success', 'data':card,
                      'counts':{'total_rooms':card['summary']['total'],
                                'room_details':sum(len(group['rooms']) for group in card['summary']['buildings'])}}
        elif tool == 'exams':
            result = {'status':'success', 'data':campus_extra.exam_view(current_exams(request,user))}
        elif tool == 'read_campus_alerts':
            result = app.state.desktop_native_portal(request,user,'read_campus_alerts',{})
            data = result['data']
            try:
                data['exams'] = campus_extra.exam_view(current_exams(request,user))['items']
                data['sources']['exam'] = 'ok'
            except ApiError as error:
                data['sources']['exam'] = 'needs_login' if error.status_code in (401,403,428) else 'failed'
                data['exams'] = []
            result['status'] = 'success' if 'ok' in data['sources'].values() else 'needs_user'
        elif tool in ('read_notifications','read_todos','read_bulletins'):
            result = app.state.desktop_native_portal(request,user,tool,args)
        elif tool == 'email_status':
            value = app.state.desktop_mail_settings(request,user)
            # Recipients and verification secrets never enter the provider transcript.
            result = {'status':'success','data': {k:value[k] for k in (
                'enabled','availability','mail_ready','reason','school_login_required',
                'template','sources','mode','send_time') if k in value}}
            result['data']['verified_email'] = bool(value.get('verified_email'))
        elif tool == 'email_preview':
            value = app.state.desktop_mail_preview(request,user,args['sources'])
            result = {'status':'success','data': {k:value[k] for k in (
                'sources','template','source_status','simulation','delivery_available','reason') if k in value}}
            # Preview token, addresses and composed mail body are kept in the local confirmation flow.
        else:
            raise ApiError(422, 'unknown_tool')
        token_for_school(request, user)
        return result

    if full_profile:
        app.state.desktop_native_tool = native_tool
    campus_desktop_profile.register(app, token_for_school, text=_text)
    if full_profile is None:
        campus_chat_tool.register(app, synthetic=synthetic, school_token=token_for_school)
    else:
        @app.get('/api/desktop/health')
        def desktop_health():
            return full_profile.health()
    return app
