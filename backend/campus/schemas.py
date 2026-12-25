# -*- coding: utf-8 -*-
"""空教室查询参数：语义由模型理解，执行边界由程序检查。"""
from datetime import date, date as CalendarDate
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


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
    end_date: date | None = Field(default=None, description='筛选截止日期；只填 start_date 时筛选当天')


class FreeClassroomRequest(BaseModel):
    date: CalendarDate
    end_date: CalendarDate | None = None
    weekdays: list[int] = Field(default_factory=list, max_length=7)
    units: list[int] | None = Field(default=None, max_length=12,
        description='具体上课节次编号，整数1至12；例如第2、4节填[2, 4]。指定节次用本字段，优先于时段；未指定时省略。')
    period: str | None = Field(default=None, max_length=20,
        description='仅用于粗粒度时段：morning（上午1至4节）、noon（中午第5节）、afternoon（下午6至9节）、evening（晚上10至12节）。只填写上述英文值；具体节次用units，不填本字段。')
    buildingId: str | None = Field(default=None, max_length=128)
    campusId: int = Field(default=3, ge=1)
    roomId: str | None = Field(default=None, max_length=128)
    seats: int | None = Field(default=None, ge=0, le=10000)
    building: str | None = Field(default=None, max_length=128)
    room: str | None = Field(default=None, max_length=128)
    room_type: str | None = Field(default=None, max_length=40)


class MemoryKey(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    key: str = Field(min_length=1, max_length=32)


class Change(MemoryKey):
    value: str = Field(min_length=1, max_length=32)


Source = Literal['notification', 'todo', 'exam']


class Sources(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    sources: list[Source] = Field(min_length=1, max_length=3)
