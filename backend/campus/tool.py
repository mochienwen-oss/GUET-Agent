# -*- coding: utf-8 -*-
"""本人课表与空教室查询；后端执行学校接口，真实结果交回模型。"""
from datetime import date, timedelta

from agent.runtime.context import RuntimeContext
from campus import tasks as campus_tasks
from core.errors import ApiError

DESCRIPTION = ('用户要求查询空教室时调用。根据用户的话提取日期、星期、节次及可选条件；'
               '后端复用当前登录用户的学校会话，返回真实空教室列表、容量及楼栋供回答。'
               '楼栋和教室按名称解析，不猜 ID；无结果、需登录和接口错误会分别返回。')

_OLD_PERIODS = {'morning': ['1', '2', '3', '4'], 'noon': ['5'],
                'afternoon': ['6', '7', '8', '9'], 'evening': ['10', '11', '12']}


def _normalize(query, previous=None, clear=()):
    previous = dict(previous or {})
    # Preserve tasks created before the full query contract was introduced.
    if 'date' in previous and 'start_date' not in previous:
        previous['start_date'] = previous.get('date')
        previous['units'] = _OLD_PERIODS.get(previous.get('period'))
        if previous.get('building_id'):
            previous['building_id'] = str(previous['building_id'])
    previous.pop('date', None)
    previous.pop('period', None)
    for key in clear or []:
        previous.pop(key, None)
        if key == 'building':
            previous.pop('building_id', None)
            previous.pop('room', None)
    if 'building' in (query or {}) and query.get('building') is not None:
        previous.pop('building_id', None)
        # A room belongs to its previous building unless the user supplied a new room too.
        if (query or {}).get('room') is None: previous.pop('room', None)
    for key, value in (query or {}).items():
        if value is not None:
            previous[key] = value.strip() if isinstance(value, str) else value
    start = previous.get('start_date')
    if not start:
        return None
    try:
        start_parsed = date.fromisoformat(start)
        if start_parsed.isoformat() != start:
            raise ValueError('日期格式无效')
        end = previous.get('end_date')
        if end:
            end_parsed = date.fromisoformat(end)
            if end_parsed.isoformat() != end or end_parsed < start_parsed:
                raise ValueError('结束日期无效')
    except (TypeError, ValueError) as error:
        raise ValueError('日期无效，请使用 YYYY-MM-DD 且结束日期不得早于起始日期') from error
    for field, allowed in [('weekdays', set(map(str, range(1, 8)))), ('units', set(map(str, range(1, 13))))]:
        values = previous.get(field)
        if values is not None:
            if not isinstance(values, list) or not values or any(str(v) not in allowed for v in values):
                raise ValueError(f'{field} 包含无效选项')
            previous[field] = list(dict.fromkeys(map(str, values)))
    if previous.get('room') and not (previous.get('building') or previous.get('building_id')):
        raise ValueError('指定教室时请一并说明所在教学楼')
    previous['campus_id'] = 3  # 学校页面当前只提供花江校区。
    return previous


def start_campus_service(runtime_context: RuntimeContext, service: str,
                         conditions: list[str] | None = None, query: dict | None = None):
    if service not in campus_tasks.SERVICES:
        raise ValueError('暂不支持该校园服务')
    query = _normalize(query)
    if query is None:
        return {'status': 'needs_user', 'data': {'message': '请先询问要查询的起始日期'}}
    record = campus_tasks.create(user_id=runtime_context.user_id,
        conversation_id=runtime_context.conversation_id, service=service,
        conditions=list(conditions or []), query=query)
    return _query_classrooms(record, runtime_context)


def continue_campus_service(runtime_context: RuntimeContext, instruction: str,
                            query: dict | None = None, clear: list[str] | None = None):
    if runtime_context.classroom_task_id:
        try:
            record = campus_tasks.load(runtime_context.classroom_task_id, user_id=runtime_context.user_id)
        except campus_tasks.TaskNotAvailable:
            record = None
        if record and (record.get('conversation_id') != runtime_context.conversation_id
                       or record.get('service') != 'empty_classroom'):
            record = None
    else:
        record = campus_tasks.latest(user_id=runtime_context.user_id,
                                     conversation_id=runtime_context.conversation_id)
    if not record:
        raise ValueError('当前会话没有校园服务任务')
    updated = _normalize(query, record.get('query'), clear)
    if updated is None:
        return {'status': 'needs_user', 'data': {'message': '请先询问要查询的起始日期'}}
    record = campus_tasks.add_instruction(record['task_id'], user_id=runtime_context.user_id,
                                          instruction=instruction)
    record = campus_tasks.set_query(record['task_id'], user_id=runtime_context.user_id, query=updated)
    return _query_classrooms(record, runtime_context)


def _query_failure(error):
    needs_user = error.status_code in (400, 401, 403, 428)
    return {'status': 'needs_user' if needs_user else 'error',
            'error': {'code': 'school_login_required' if error.status_code in (401, 403, 428)
                      else 'invalid_query' if error.status_code == 400 else 'school_query_failed',
                      'detail': error.message}}


def _query_classrooms(record, runtime_context):
    from campus.classrooms import FreeClassroomRequest, query_free_classrooms
    query = record['query']
    body = FreeClassroomRequest(date=query['start_date'], end_date=query.get('end_date'),
        weekdays=query.get('weekdays') or [], units=query.get('units'),
        building=query.get('building'), buildingId=query.get('building_id'),
        room=query.get('room'), room_type=query.get('room_type'), seats=query.get('seats'),
        campusId=query['campus_id'])
    try:
        result = query_free_classrooms(body, runtime_context.session_token)
    except ApiError as error:
        failure = _query_failure(error)
        campus_tasks.update_status(record['task_id'], user_id=runtime_context.user_id,
                                   status='needs_user' if failure['status'] == 'needs_user' else 'failed',
                                   detail=error.message)
        return failure
    saved = campus_tasks.save_result(record['task_id'], user_id=runtime_context.user_id,
        date=result['date'], units=result['units'], summary=result['summary'], query=query)
    return {'status': 'success', 'data': {'task_id': record['task_id'], 'query': query,
            **result, 'queried_at': saved['result']['saved_at']}}


def _filter_course_dates(table, start, end):
    """按真实学期起始周、星期与 weekIndexes 筛选，不靠课程文字猜周次。"""
    semester = table.get('semester') or {}
    try:
        first = date.fromisoformat(str(semester['startDate'])[:10])
        last = date.fromisoformat(str(semester['endDate'])[:10])
    except (KeyError, ValueError, TypeError):
        return list(table.get('activities') or []), '课表缺少有效的学期起止日期，未按日期筛选，请依据原始周次核对。'
    week_start = first
    selected, unknown = [], False
    for activity in table.get('activities') or []:
        weeks = activity.get('weekIndexes') or []
        dates = []
        current = max(start, first)
        while current <= min(end, last):
            week = (current - week_start).days // 7 + 1
            if current.isoweekday() == activity.get('weekday') and (not weeks or week in weeks):
                dates.append(current.isoformat())
            current += timedelta(days=1)
        if dates:
            if weeks:
                selected.append(dict(activity, dates=dates))
            else:
                selected.append(dict(activity, date_filter_unknown=True))
                unknown = True
    return selected, '部分课程缺少可核实的周次编号，已保留原始活动；不能据此断言该日期无课。' if unknown else ''


def get_course_table(runtime_context: RuntimeContext, refresh=False, semester_id=None,
                     start_date=None, end_date=None, *, load_table=None, sync_table=None):
    from campus.schedule import load_course_table, synchronize_course_table
    start = date.fromisoformat(str(start_date)) if start_date else None
    end = date.fromisoformat(str(end_date)) if end_date else start
    if end and (not start or end < start):
        raise ValueError('日期范围无效，请提供起始日期，且结束日期不得早于起始日期')
    loader = load_table or load_course_table
    synchronize = sync_table or synchronize_course_table
    table = loader(runtime_context.user_id)
    # 日期位于其他学期时，使用学校已返回的学期列表，不按学期编号推算。
    if table and start and semester_id is None:
        for item in table.get('semesters') or []:
            if str(item.get('startDate') or '')[:10] <= start.isoformat() <= str(item.get('endDate') or '')[:10]:
                semester_id = item['id']
                break
    selected_id = (table.get('semester') or {}).get('id') if table else None
    should_sync = refresh or table is None or (semester_id is not None and str(selected_id) != str(semester_id))
    if should_sync:
        try:
            table = synchronize(runtime_context.user_id, runtime_context.session_token,
                                             semester_id if semester_id is not None else selected_id,
                                             **({"persist": False} if runtime_context.school_course_read_only else {}))
        except ApiError as error:
            return _query_failure(error)
    data = {key: table.get(key) for key in ('semester', 'semesters', 'activities', 'layout',
                                           'unplaced', 'courseRemarks', 'synced_at', 'warnings')}
    data['source'] = 'school_sync' if should_sync else 'saved_course_table'
    if start:
        data['activities'], warning = _filter_course_dates(table, start, end)
        data['date_range'] = {'start_date': start.isoformat(), 'end_date': end.isoformat()}
        if warning:
            data['warning'] = warning
        # 不把跨学期范围的局部数据描述成全范围结果。
        semester = table.get('semester') or {}
        semester_end = str(semester.get('endDate') or '')[:10]
        semester_start = str(semester.get('startDate') or '')[:10]
        if semester_start and semester_end and (start.isoformat() < semester_start or end.isoformat() > semester_end):
            data['scope_note'] = '仅包含所返回学期的数据，查询范围超出该学期的部分未查询。'
    return {'status': 'success', 'data': data}
