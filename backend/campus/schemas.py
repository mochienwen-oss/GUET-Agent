# -*- coding: utf-8 -*-
"""空教室查询参数：语义由模型理解，执行边界由程序检查。"""
from datetime import date, date as CalendarDate
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class EmptyClassroomQuery(BaseModel):
    start_date: str | None = Field(default=None, description='起始日期，YYYY-MM-DD；无法确定时不要猜')
    end_date: str | None = Field(default=None, description='结束日期，YYYY-MM-DD；未指定留空')
    weekdays: list[str] | None = Field(default=None, description='指定星期编号数组，周一至周日为 1 至 7；未指定留空')
    units: list[str] | None = Field(default=None, description='学校接口节次编号数组；未指定留空表示全天')
    building: str | None = Field(default=None, description='用户指定的教学楼名称，不知道时不要编造编号')
    room: str | None = Field(default=None, description='用户指定的教室名称或教室号')
    room_type: str | None = Field(default=None, description='教室类型：普通、电教室、语音室、机房、实验室、专业实验室、基础实验室、实验场所、其他')
    seats: int | None = Field(default=None, ge=0, description='用户明确要求的最少座位数')


class CampusArgs(BaseModel):
    service: Literal['empty_classroom'] = Field(description='校园服务，目前为查询空教室')
    conditions: list[str] = Field(default_factory=list, description='用户明确说出的原始查询条件')
    query: EmptyClassroomQuery = Field(default_factory=EmptyClassroomQuery, description='根据用户需求提取的查询条件')


class CampusContinueArgs(BaseModel):
    instruction: str = Field(description='用户补充的查询要求原文')
    query: EmptyClassroomQuery = Field(default_factory=EmptyClassroomQuery, description='本次明确修改的条件，其余不填')
    clear: list[Literal['end_date', 'weekdays', 'units', 'building', 'room', 'room_type', 'seats']] = Field(
        default_factory=list, description='用户明确取消的过滤条件，例如不限楼栋时清除 building')


class CourseTableArgs(BaseModel):
    refresh: bool = Field(default=False, description='用户要求更新、重新同步时设为 true；默认读取本人最近同步的课表，无缓存时自动同步')
    semester_id: int | None = Field(default=None, ge=1, description='仅使用工具返回的 semesters 中的真实学期 ID，不猜编号；未指定读取最近同步学期')
    start_date: date | None = Field(default=None, description='需要筛选某日或某周时填写起始日期 YYYY-MM-DD；未指定则返回整个学期')
    end_date: date | None = Field(default=None, description='截止日期不能单独填写或早于 start_date；只填 start_date 时筛选当天')

    @model_validator(mode='after')
    def ordered_course_dates(self):
        if self.end_date and (not self.start_date or self.end_date < self.start_date):
            raise ValueError('结束日期需要起始日期，且不得早于起始日期')
        return self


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

ClassroomPeriod = Literal[tuple(PERIOD_UNITS)]
ClassroomType = Literal[tuple(ROOM_TYPES)]
Weekday = Annotated[int, Field(ge=1, le=7)]
LessonUnit = Annotated[int, Field(ge=1, le=12)]


class FreeClassroomRequest(BaseModel):
    date: CalendarDate = Field(description='查询起始日（YYYY-MM-DD）；只给此字段时查当天。')
    end_date: CalendarDate | None = Field(default=None, description='查询截止日，不得早于 date。')
    weekdays: list[Weekday] = Field(default_factory=list, max_length=7, description='星期一至日为 1–7；空数组不按星期过滤。')
    units: list[LessonUnit] | None = Field(default=None, max_length=12,
        description='具体上课节次编号，整数1至12；例如第2、4节填[2, 4]。指定节次用本字段，优先于时段；未指定时省略。')
    period: ClassroomPeriod | None = Field(default=None,
        description='仅用于粗粒度时段：morning（上午1至4节）、noon（中午第5节）、afternoon（下午6至9节）、evening（晚上10至12节）。只填写上述英文值；具体节次用units，不填本字段。')
    buildingId: str | None = Field(default=None, max_length=128, description='学校目录中的教学楼 ID；只知道名称时使用 building，不猜 ID。')
    campusId: int = Field(default=3, ge=1, description='学校校区目录中的 ID；默认 3（花江）。')
    roomId: str | None = Field(default=None, max_length=128, description='所选教学楼目录中的教室 ID，需同时指定教学楼。')
    seats: int | None = Field(default=None, ge=0, le=10000, description='所需最少座位数，而非精确座位数。')
    building: str | None = Field(default=None, max_length=128, description='学校教学楼名称；名称和 ID 同传时必须对应同一栋楼。')
    room: str | None = Field(default=None, max_length=128, description='学校教室名称或编号，需同时指定教学楼。')
    room_type: ClassroomType | None = Field(default=None, description='学校教室类型名称；不限制类型时省略。')

    @field_validator('period', 'room_type', mode='before')
    @classmethod
    def empty_selector_is_omitted(cls, value):
        # The original school form also accepts a blank selector as "unfiltered".
        return None if value == '' else value

    @model_validator(mode='after')
    def valid_combination(self):
        if self.end_date and self.end_date < self.date:
            raise ValueError('结束日期不得早于起始日期')
        if (self.room or self.roomId) and not (self.building or self.buildingId):
            raise ValueError('指定教室时请一并说明教学楼')
        return self


OPTIONS = {"answer_style": ("brief", "detailed"), "timetable_view": ("day", "week"),
           "notification_view": ("all", "unread"), "permission_reminder": ("ask_each_time", "show_scope")}
PreferenceName = Literal[tuple(OPTIONS)]
PreferenceValue = Literal[tuple(dict.fromkeys(v for values in OPTIONS.values() for v in values))]


class MemoryKey(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    key: PreferenceName = Field(description='可管理的校园偏好键。')


class Change(MemoryKey):
    value: PreferenceValue = Field(description='键与允许值：' + '；'.join(
        f"{key}: {' / '.join(values)}" for key, values in OPTIONS.items()))

    @model_validator(mode='after')
    def supported_value(self):
        if self.value not in OPTIONS[self.key]:
            raise ValueError(f"{self.key} 仅支持：{' / '.join(OPTIONS[self.key])}")
        return self


Source = Literal['notification', 'todo', 'exam']


class Sources(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    sources: list[Source] = Field(min_length=1, max_length=3)
