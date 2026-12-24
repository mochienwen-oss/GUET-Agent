"""Registered additional campus capabilities. The model cannot select a principal or send an email."""
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from application import campus_chat_tool as rooms_api
from core.errors import ApiError


class NoArguments(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class MailSources(NoArguments):
    sources: list[Literal['notification', 'todo', 'exam']] = Field(min_length=1, max_length=3)
    @field_validator('sources')
    @classmethod
    def distinct(cls, v):
        if len(set(v)) != len(v):
            raise ValueError('duplicate source')
        return v


@dataclass(frozen=True)
class Spec:
    parameters: type[BaseModel]
    description: str
    permission: str = 'school_read'


SPECS = {
    'free_classrooms': Spec(rooms_api.Query, '查询桂电花江校区空教室；需给出日期，可指定节次、楼栋、教室和容量，不预约。'),
    'exams': Spec(NoArguments, '读取当前学期课表中已标注的临近考试，非独立排考数据库。'),
    'email_status': Spec(NoArguments, '查看本人校园邮件通知偏好、投递可用性和收件地址是否已验证；不显示地址。'),
    'email_preview': Spec(MailSources, '生成通知、教学待办或考试的邮件预览；不发送，投递由用户到邮件界面确认。', 'draft_only'),
}
CAMPUS_EXTRA_TOOLS = tuple(SPECS)


def exam_view(rows):
    if not isinstance(rows, list):
        raise ApiError(502,'exam_schedule_unverified')
    items = []
    for row in rows:
        if not isinstance(row, dict) or not rooms_api._text(row.get('title'),180):
            raise ApiError(502,'exam_schedule_unverified')
        items.append({k: rooms_api._text(row.get(k), 180) or None for k in ('title','detail','course','when','due')})
    return {'items': items,'source':'term_timetable','scope':'upcoming_marked','count':len(items)}


def perform(tool, args, *, synthetic, rooms, exams, settings, preview):
    if tool not in SPECS:
        return '未执行：不支持此操作。','not_executed',{}
    try:
        raw = SPECS[tool].parameters.model_validate(args).model_dump(exclude_none=True)
        if tool == 'free_classrooms':
            q=rooms_api._normalize(raw)
            school=rooms(q)
            if not isinstance(school,dict) or school.get('date')!=q.date.isoformat() or (
                    school.get('end_date',q.date.isoformat())!=q.end_date.isoformat()):
                raise ApiError(502,'classroom_range_unverified')
            card=rooms_api._card(school,q,synthetic)
            expected = q.units or rooms_api.classrooms.PERIOD_UNITS.get(q.period,list(range(1,13)))
            if {int(n) for n in card['units']} != set(expected):
                raise ApiError(502,'classroom_period_unverified')
            if q.weekdays and sorted(map(str,q.weekdays)) != sorted(school.get('weekdays') or []):
                raise ApiError(502,'classroom_weekdays_unverified')
            n=card['summary']['total']
            found=[f"{g['name']} {r['name'] or r['code']}" for g in card['summary']['buildings'] for r in g['rooms']][:12]
            return f"{q.date} 至 {q.end_date}，第{','.join(card['units'])}节，查询到 {n} 间空教室。"+('例如：'+'、'.join(found) if found else ''),'verified',{'count':n,'shown':len(found)}
        if tool=='exams':
            v=exam_view(exams());items=v['items']
            if not items:
                return '当前学期课表未发现未结束的考试标注；这不等于没有考试。','verified',{'count':0}
            return '当前学期课表中的考试标注（不是独立排考表）：\n'+'\n'.join((row['title']+'：'+(row['detail'] or row['when'] or '时间待确认')) for row in items[:12]),'verified',{'count':len(items),'shown':min(12,len(items))}
        if tool=='email_status':
            v=settings(); state=v.get('availability')
            if state not in ('ready','simulation','unavailable'):
                raise ApiError(502,'email_status_unverified')
            desc={'ready':'已配置','simulation':'合成演示，不向外投递','unavailable':'未配置'}[state]
            return f"邮件服务：{desc}；收件地址{'已' if v.get('verified_email') else '未'}验证；自动通知{'开启' if v.get('enabled') else '关闭'}。",'verified',{}
        v=preview(raw['sources'])
        if not isinstance(v,dict) or not isinstance(v.get('source_status'),dict):
            raise ApiError(502,'email_preview_unverified')
        valid=any(s=='ok' for s in v['source_status'].values())
        if not valid: return '所选资料暂未取到，邮件未发送。','not_verified',{}
        return ('已生成校园邮件预览，尚未发送。' + ('请在邮件界面核对内容和收件人后确认。' if v.get('delivery_available') else '当前不具备投递条件。'),
                'verified' if all(s=='ok' for s in v['source_status'].values()) else 'partial',{})
    except ValidationError:
        return '工具参数不完整或不被支持，尚未执行。','needs_user',{}
    except ApiError as err:
        if err.status_code in (401,428):
            auth='verification_required' if 'mfa' in str(err.message) else 'login_required'
            return ('需要先完成教学平台验证。' if auth=='verification_required' else '需要重新登录校园账号。'),'needs_user',{'auth':auth}
        if err.status_code in (400,422):
            return '请核对查询日期、范围或筛选条件。','needs_user',{}
        return '数据来源当前不可用，结果未核实。','not_verified',{}
