# -*- coding: utf-8 -*-
"""网页端的课程表同步。

与空教室查询同一条路：用户在网页端完成学校账号登录后，会话留在服务端
（security/school_auth.remember_session），这里按登录会话代发请求。

接口链路（2026-11-01 抓包验证，见 run/campus-capture.jsonl）：
1. GET /student/for-std/course-table          页面 HTML，服务端 JSP 渲染了三个关键变量：
     const bizTypeId = 2;            业务类型（本科生）
     var personId   = 181426;        学生个人 ID（即 get-data 的 dataId）
     var studentIds = [228725];      学生课表 ID
   以及 var semesters = JSON.parse('...') —— 完整学期列表（含起止日期）。
2. GET /student/for-std/course-table/semester/{sid}/print-data?semesterId={sid}&hasExperiment=true
   全量课表 JSON：studentTableVms[0].activities[]，每条即一节课。

切学期只变 semesterId，dataId/bizTypeId 不变（抓包实测 321→302→321）。
数据按用户落盘 backend/data/course_tables/{user_id}.json（本地数据，不入库）。
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, Request

from core.errors import ApiError
from database.db import User
from notifications.mail import BEIJING, utcnow
from security import school_auth
from security.auth import require_auth

router = APIRouter()

BASE = 'https://bkjwtest.guet.edu.cn'
COURSE_TABLE_PAGE = BASE + '/student/for-std/course-table'
TIMEOUT = 20.0
# 抓包时页面用的是 jQuery $.ajax，会带 X-Requested-With；这里保持同形请求。
HEADERS = {'Accept': 'application/json', 'X-Requested-With': 'XMLHttpRequest',
           'Referer': COURSE_TABLE_PAGE}

STORE_DIR = Path(__file__).resolve().parents[1] / 'data' / 'course_tables'


def _cookie_jar(cookies):
    jar = httpx.Cookies()
    for cookie in cookies:
        domain = (cookie.get('domain') or '').lstrip('.') or 'bkjwtest.guet.edu.cn'
        jar.set(cookie['name'], cookie['value'], domain=domain,
                path=cookie.get('path') or '/')
    return jar


def _store_path(user_id: int) -> Path:
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    return STORE_DIR / f'{user_id}.json'


def _parse_semesters(html: str) -> list[dict]:
    """页面里的 var semesters = JSON.parse('...') 是唯一干净的学期枚举来源。"""
    match = re.search(r"var\s+semesters\s*=\s*JSON\.parse\(\s*'(.+?)'\s*\)", html, re.S)
    if not match:
        return []
    try:
        # 外层是 JS 单引号字符串字面量（含 \" 与 \uXXXX 转义），先还原成真字符串。
        raw = json.loads('"' + match.group(1) + '"')
        semesters = json.loads(raw)
        return semesters if isinstance(semesters, list) else []
    except ValueError:
        return []


def _current_semester(semesters: list[dict]) -> int | None:
    """今天落在 startDate~endDate 里的学期即当前学期；找不到就取列表第一个。"""
    today = datetime.now(BEIJING).date().isoformat()
    for item in semesters:
        start = str(item.get('startDate') or '')
        end = str(item.get('endDate') or '')
        if start <= today <= end:
            return int(item['id'])
    return int(semesters[0]['id']) if semesters and semesters[0].get('id') else None


def _parse_page(html: str) -> dict:
    """从课表页 HTML 提取 bizTypeId / personId / studentId / 当前学期。

    所有正则都用真实抓包页面验证过（run/campus-capture.jsonl）。
    """
    def need(pattern: re.Pattern, name: str) -> str:
        found = pattern.search(html)
        if not found:
            raise ApiError(502, f'课表页面结构已变化，无法识别{name}，请反馈')
        return found.group(1)

    biz_type = need(re.compile(r'(?:const|var|let)\s+bizTypeId\s*=\s*(\d+)'), '业务类型')
    person_id = need(re.compile(r'var\s+personId\s*=\s*(\d+)'), '学生标识')
    student_id = need(re.compile(r'var\s+studentIds\s*=\s*\[(\d+)'), '课表标识')

    semesters = _parse_semesters(html)
    semester_id = _current_semester(semesters)
    if semester_id is None:
        # 兜底：currentSemester 字面量里最后一个 'id' 是学期 id（第一个属于 calendarAssoc）。
        match = re.search(r'var\s+currentSemester\s*=\s*(\{.*?\});\s*\n', html, re.S)
        if not match:
            raise ApiError(502, '课表页面缺少学期信息，请稍后重试')
        ids = re.findall(r"'id':\s*(\d+)", match.group(1))
        if not ids:
            raise ApiError(502, '课表页面缺少学期信息，请稍后重试')
        semester_id = int(ids[-1])

    return {'bizTypeId': int(biz_type), 'personId': int(person_id),
            'studentId': int(student_id), 'semesterId': semester_id,
            'semesters': semesters}


def _slim_activity(item: dict) -> dict | None:
    """print-data 的 activities[] 元素字段很多，只保留前端表格需要的。"""
    if not isinstance(item, dict):
        return None
    course_type = (item.get('courseType') or {}).get('nameZh') or ''
    return {
        'lessonId': item.get('lessonId'),
        'courseCode': str(item.get('courseCode') or ''),
        'courseName': str(item.get('courseName') or '').strip(),
        'courseType': str(course_type),
        'lessonRemark': str(item.get('lessonRemark') or '').strip(),
        'isExam': item.get('isExam') is True,
        'examTime': str(item.get('examTime') or '').strip(),
        'weekday': int(item.get('weekday') or 0),
        'startUnit': int(item.get('startUnit') or 0),
        'endUnit': int(item.get('endUnit') or item.get('startUnit') or 0),
        'startTime': str(item.get('startTime') or ''),
        'endTime': str(item.get('endTime') or ''),
        'weeksStr': str(item.get('weeksStr') or ''),
        'weekIndexes': [int(w) for w in (item.get('weekIndexes') or []) if str(w).isdigit()],
        'room': str(item.get('room') or '').strip(),
        'roomDescribe': str(item.get('roomDescribe') or '').strip(),
        'building': str(item.get('building') or '').strip(),
        'campus': str(item.get('campus') or '').strip(),
        'teachers': [str(t) for t in (item.get('teachers') or [])],
        'credits': item.get('credits'),
    }


def _slim_table_from(slim_list: list[dict]) -> dict:
    """只保留有排课信息的活动（weekday 有效且有课名）；无排课的教学班走 unplaced 对账。"""
    return {
        'activities': [a for a in slim_list if a['weekday'] and a['courseName']],
    }


def _extract_teachers(lesson: dict) -> list[str]:
    names: list[str] = []
    for assignment in lesson.get('teacherAssignmentList') or []:
        person = (assignment or {}).get('person') or {}
        name = person.get('nameZh')
        if name:
            names.append(str(name))
    return names


def _fetch_school(cookies, url: str, *, json_expect: bool) -> httpx.Response:
    try:
        with httpx.Client(cookies=_cookie_jar(cookies), timeout=TIMEOUT,
                          follow_redirects=False, headers=HEADERS) as client:
            response = client.get(url)
    except httpx.HTTPError:
        raise ApiError(503, '暂时无法连接教务系统，请稍后重试')
    if response.status_code in (301, 302, 303, 307, 308, 401):
        raise ApiError(428, '学校会话已过期，请重新使用学校账号登录 SAI 后同步')
    if response.status_code != 200:
        raise ApiError(502, '教务系统返回异常（%d）' % response.status_code)
    if json_expect:
        try:
            response.json()
        except ValueError:
            raise ApiError(428, '学校会话已失效，请重新使用学校账号登录 SAI 后同步')
    return response


@router.post('/campus/course-table/sync')
def sync_course_table(request: Request, semesterId: int | None = None, notificationBatch: bool = False,
                      user: User = Depends(require_auth)):
    """重新从教务系统拉一遍课表（学期自动识别为当前学期）。"""
    from notifications.campus import school_error_status
    from notifications.service import record_collection

    token, observed = request.state.sai_session_token, utcnow()
    try:
        return synchronize_course_table(user.id, token, semesterId,
                                        finish_notification_batch=not notificationBatch)
    except ApiError as error:
        if semesterId is None:
            try:
                record_collection(user.id, token, observed, {'exam': (school_error_status(error), [])},
                                  finish=not notificationBatch)
            except Exception as record_error:
                logging.getLogger(__name__).warning('email_collection_failed kind=%s', type(record_error).__name__)
        raise


def synchronize_course_table(user_id: int, session_token: str, semester_id: int | None = None,
                             *, persist=True, finish_notification_batch=True):
    """学校同步逻辑供网页和本人课表工具共用。"""
    observed = utcnow()
    cookies = school_auth.session_cookies(session_token)
    if not cookies:
        raise ApiError(428, '学校会话不可用，请重新使用学校账号登录 SAI 后同步')

    page = _fetch_school(cookies, COURSE_TABLE_PAGE, json_expect=False).text
    parsed = _parse_page(page)
    sid = parsed['semesterId'] if semester_id is None else semester_id
    if semester_id is not None and sid != parsed['semesterId'] and not any(str(s.get('id')) == str(sid) for s in parsed['semesters'] if isinstance(s, dict)):
        raise ApiError(400, '该学期不在学校返回的可选学期中，请同步后重试')

    print_url = (BASE + f'/student/for-std/course-table/semester/{sid}/print-data'
                 f'?semesterId={sid}&hasExperiment=true')
    response = _fetch_school(cookies, print_url, json_expect=True)
    try:
        data = response.json()
    except ValueError:
        raise ApiError(502, '教务系统返回的课表数据无法识别')

    if not isinstance(data, dict) or not isinstance(data.get('studentTableVms'), list):
        raise ApiError(502, '教务系统返回的课表数据无法识别')
    vms = data['studentTableVms']

    semester_info = next((s for s in parsed['semesters'] if str(s.get('id')) == str(sid)), None)
    # 保留同一教学班的不同排课活动，仅合并完全相同的活动。
    slim_list: list[dict] = []
    seen_activities: set[str] = set()
    seen_lids: set[int] = set()
    for vm in vms:
        for item in (vm.get('activities') or []):
            slim = _slim_activity(item)
            if not slim:
                continue
            key = json.dumps(slim, ensure_ascii=False, sort_keys=True)
            if key in seen_activities:
                continue
            seen_activities.add(key)
            lid = slim.get('lessonId')
            if lid is not None:
                seen_lids.add(lid)
            slim_list.append(slim)
    table = _slim_table_from(slim_list)
    table['warnings'] = []
    # 仅展示教务系统实际返回的课程备注。
    course_remarks: list[dict] = []
    seen_remarks = set()
    def add_remark(name, remark, lesson_id=None):
        name, remark = str(name or '').strip(), str(remark or '').strip()
        key = (name, remark, lesson_id)
        if name and remark and key not in seen_remarks:
            seen_remarks.add(key)
            course_remarks.append({'courseName': name, 'remark': remark, 'lessonId': lesson_id})
    for vm in vms:
        for item in vm.get('activities') or []:
            if isinstance(item, dict):
                add_remark(item.get('courseName'), item.get('lessonRemark'), item.get('lessonId'))
        for item in (vm.get('arrangedLessonSearchVms') or []) + (vm.get('lessonSearchVms') or []):
            if isinstance(item, dict):
                add_remark((item.get('course') or {}).get('nameZh'), item.get('remark'), item.get('id'))
    table['courseRemarks'] = course_remarks
    vm0 = (vms[0] or {}) if vms else {}
    table['student'] = {
        'name': str(vm0.get('name') or ''),
        'code': str(vm0.get('code') or ''),
        'grade': str(vm0.get('grade') or ''),
        'department': str(vm0.get('department') or ''),
        'major': str(vm0.get('major') or ''),
        'adminclass': str(vm0.get('adminclass') or ''),
    }
    table['semester'] = {
        'id': sid,
        'nameZh': str((semester_info or {}).get('nameZh') or f'学期 {sid}'),
        'startDate': str((semester_info or {}).get('startDate') or ''),
        'endDate': str((semester_info or {}).get('endDate') or ''),
    }
    table['semesters'] = [
        {'id': s['id'], 'nameZh': str(s.get('nameZh') or ''),
         'startDate': str(s.get('startDate') or ''), 'endDate': str(s.get('endDate') or '')}
        for s in parsed['semesters'] if isinstance(s, dict) and s.get('id') is not None
    ]
    # 节次定义（哪一行是"中午"、unit 编号与学校显示节次的对应）——
    # 学校 UI 的行结构以这个接口为准，前端照它渲染；失败则前端走内置回退。
    try:
        units_url = BASE + f'/student/ws/time-table-layout/course-units?semesterId={sid}'
        units = _fetch_school(cookies, units_url, json_expect=True).json().get('data') or []
        table['layout'] = [{'indexNo': int(u['indexNo']), 'nameZh': str(u.get('nameZh') or '')}
                           for u in units if isinstance(u, dict) and u.get('indexNo') is not None]
    except Exception:
        table['layout'] = []
        table['warnings'].append('学校节次布局读取未完成，节次名称需结合实际起止时间核对。')
    # 完整性对账：get-data（官网渲染的数据源）里有 lessons 全集，
    # 其中没有排课活动的教学班（实践/科研类，scheduleText 为空）列到 unplaced，
    # 前端在表格下方展示，保证"选了的课一门不少"。
    try:
        getdata_url = (BASE + f'/student/for-std/course-table/get-data'
                       f'?semesterId={sid}&dataId={parsed["personId"]}&bizTypeId={parsed["bizTypeId"]}')
        lessons = _fetch_school(cookies, getdata_url, json_expect=True).json().get('lessons') or []
        unplaced = []
        for lesson in lessons:
            if not isinstance(lesson, dict):
                continue
            lid = lesson.get('id')
            course = lesson.get('course') or {}
            name = str(course.get('nameZh') or '').strip()
            add_remark(name, lesson.get('remark'), lid)
            if lid is None or lid in seen_lids:
                continue
            if not name:
                continue
            unplaced.append({'lessonId': lid,
                             'code': str(lesson.get('code') or ''),
                             'name': name,
                             'teachers': _extract_teachers(lesson)})
        table['unplaced'] = unplaced
    except Exception:
        table['unplaced'] = []
        table['warnings'].append('未排固定时段课程的完整性核对未完成，不能据此断言没有其他课程。')
    table['synced_at'] = datetime.now(timezone.utc).astimezone().isoformat(timespec='seconds')

    if persist:
        path = _store_path(user_id)
        path.write_text(json.dumps(table, ensure_ascii=False), encoding='utf-8')
        if sid == parsed['semesterId']:
            from notifications.campus import extract_exam_events
            from notifications.service import record_collection

            try:
                record_collection(user_id, session_token, observed,
                                  {'exam': ('ok', extract_exam_events(table, observed))},
                                  finish=finish_notification_batch)
            except Exception as error:
                logging.getLogger(__name__).warning('email_collection_failed kind=%s', type(error).__name__)
    return table


@router.get('/campus/course-table')
def get_course_table(request: Request, user: User = Depends(require_auth)):
    """读取最近一次同步的课表；没同步过返回 table: null，不报错。"""
    return {'table': load_course_table(user.id)}


def load_course_table(user_id: int):
    path = _store_path(user_id)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else None
    except (ValueError, OSError):
        return None
