"""Classroom decision and pre-handler validation for the existing campus tool."""
from datetime import timedelta
import re
from typing import Literal
from unicodedata import normalize

from pydantic import Field, ValidationError, field_validator, model_validator

from campus.parameter_contract import (InvalidParameters, NeedsUser, Parameters, iso_date,
                                        parse_parameters, provider_schema)


Unit = Literal["1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12"]
Weekday = Literal["1", "2", "3", "4", "5", "6", "7"]
RoomType = Literal["普通", "电教室", "语音室", "机房", "实验室", "专业实验室", "基础实验室", "实验场所", "其他"]
Clear = Literal["end_date", "weekdays", "units", "building", "room", "room_type", "seats"]


class ClassroomQuery(Parameters):
    start_date: str | None = Field(None, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$",
                                   description="Explicit starting date YYYY-MM-DD. Null or omitted means unchanged.")
    end_date: str | None = Field(None, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$",
                                 description="Explicit ending date YYYY-MM-DD. Null or omitted means unchanged.")
    weekdays: list[Weekday] | None = Field(None, min_length=1, max_length=7)
    units: list[Unit] | None = Field(None, min_length=1, max_length=12)
    building: str | None = Field(None, min_length=1, max_length=128)
    room: str | None = Field(None, min_length=1, max_length=128)
    room_type: RoomType | None = None
    seats: int | None = Field(None, ge=0, le=10000)

    @field_validator("start_date", "end_date")
    @classmethod
    def check_date(cls, value):
        if value is not None:
            iso_date(value)
        return value

    @field_validator("building", "room")
    @classmethod
    def check_identifier(cls, value):
        if value is not None and (not value.strip() or any(not c.isprintable() for c in value)
                                  or re.search(r"[:/\\@]", value)):
            raise ValueError("Invalid room or building identifier.")
        return value

    @field_validator("units", "weekdays")
    @classmethod
    def no_repetition(cls, value):
        if value is not None and len(value) != len(set(value)):
            raise ValueError("Duplicate slot.")
        return value


class ClassroomDecision(Parameters):
    decision: Literal["ready", "needs_user"]
    reason: Literal["missing_date", "ambiguous_date", "missing_building", "unsupported_conditions"] | None = None
    query: ClassroomQuery = Field(default_factory=ClassroomQuery)
    clear: list[Clear] = Field(default_factory=list, max_length=7,
                              description="Only explicitly removed filters; null in query does not clear.")

    @model_validator(mode="after")
    def consistency(self):
        if (self.decision == "ready") != (self.reason is None):
            raise ValueError("Inconsistent decision.")
        if len(self.clear) != len(set(self.clear)) or any(
                getattr(self.query, key) is not None for key in self.clear):
            raise ValueError("Conflicting clear.")
        return self


CLASSROOM_JSON_SCHEMA = provider_schema("classroom_slots_v1", ClassroomDecision)

MESSAGES = {
    "missing_date": "请补充要查询的日期，例如明天。",
    "ambiguous_date": "日期或范围不明确，请提供具体日期。",
    "missing_building": "指定教室时，请同时提供所在教学楼。",
    "unsupported_conditions": "请确认查询条件；目前仅支持花江校区。",
}

_DATE_TOKEN = re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)|大后天|今天|明天|后天|昨天|(?:(?:本|这|下|上)(?:周|星期))[一二三四五六日天]")
_CLEARS = {
    "building": r"不限(?:楼栋|教学楼)|取消(?:楼栋|教学楼)限制",
    "room": r"不限教室(?:号)?|取消教室(?:号)?限制",
    "units": r"全天|不限(?:节次|时段)",
    "weekdays": r"不限(?:星期|周几)",
    "end_date": r"只查(?:当天|一天)|取消截止日期",
    "room_type": r"不限(?:教室类型|类型)",
    "seats": r"不限(?:座位数|人数|容量)",
}
_PERIODS = {"上午": ["1", "2", "3", "4"], "中午": ["5"],
            "下午": ["6", "7", "8", "9"], "晚上": ["10", "11", "12"]}


def parse_classroom(raw):
    return parse_parameters(raw, ClassroomDecision)


def _dates(question, today):
    result = []
    for match in _DATE_TOKEN.finditer(normalize("NFKC", question)):
        token = match[0]
        if token[0].isdigit():
            try:
                result.append(iso_date(token))
            except ValueError:
                raise NeedsUser(MESSAGES["ambiguous_date"]) from None
        elif token in ("大后天", "今天", "明天", "后天", "昨天"):
            result.append(today + timedelta(days={"昨天": -1, "今天": 0, "明天": 1, "后天": 2, "大后天": 3}[token]))
        else:
            week = {"本": 0, "这": 0, "上": -7, "下": 7}[token[0]]
            weekday = "一二三四五六日".index(token[-1].replace("天", "日"))
            result.append(today + timedelta(days=week + weekday - today.weekday()))
    return list(dict.fromkeys(result))


def prepare_classroom(decision, question, *, today, previous=None):
    from campus.tool import _normalize

    if decision.decision == "needs_user":
        raise NeedsUser(MESSAGES[decision.reason])
    text = normalize("NFKC", question)
    if re.search(r"(?:尧山|金鸡岭|北海|其他|别的)校区", text):
        raise NeedsUser(MESSAGES["unsupported_conditions"])
    values = decision.query.model_dump(exclude_none=True)
    dates = [day for day in date_evidence(text, today=today) if day is not None]
    supplied = [values[field] for field in ("start_date", "end_date") if field in values]
    if (supplied != [day.isoformat() for day in dates]
            or len(dates) > 1 and (len(dates) != 2 or not re.search(r"到|至|—|~", text))
            or re.search(r"(?:周末|未来|最近|下周末|\d+月\d+日)", text)):
        raise NeedsUser(MESSAGES["ambiguous_date"])
    if not dates and not previous:
        raise NeedsUser(MESSAGES["missing_date"])
    for field in decision.clear:
        if not re.search(_CLEARS[field], text):
            raise InvalidParameters("Unstated filter clear.")
    for field in ("building", "room", "room_type"):
        if field in values and normalize("NFKC", values[field]).strip() not in text:
            raise InvalidParameters("Unstated classroom filter.")
    if "seats" in values and not re.search(rf"(?<!\d){values['seats']}\s*(?:人|座)", text):
        raise InvalidParameters("Unstated capacity.")
    periods = [period for period in _PERIODS if period in text]
    if periods and (len(periods) != 1 or values.get("units") != _PERIODS[periods[0]]):
        raise NeedsUser("请确认要查询的节次或时段。")
    if not periods and "units" in values:
        stated = re.findall(r"(?<!\d)(1[0-2]|[1-9])\s*节", text)
        if stated != values["units"]:
            raise NeedsUser("请确认要查询的节次或时段。")
    if "weekdays" in values:
        stated = [str("一二三四五六日天".index(w) % 7 + 1)
                  for w in re.findall(r"(?:周|星期)([一二三四五六日天])", text)]
        if stated != values["weekdays"]:
            raise NeedsUser("请确认要查询的星期。")
    try:
        effective = _normalize(values, previous, decision.clear)
        if effective is None:
            raise NeedsUser(MESSAGES["missing_date"])
        validated = ClassroomQuery.model_validate({key: effective.get(key) for key in ClassroomQuery.model_fields}, strict=True)
        if validated.end_date and (iso_date(validated.end_date) - iso_date(validated.start_date)).days > 31:
            raise InvalidParameters("Range exceeds limit.")
    except ValidationError:
        raise InvalidParameters("Invalid classroom filter.") from None
    except ValueError as error:
        if isinstance(error, (NeedsUser, InvalidParameters)):
            raise
        if values.get("room") and not (values.get("building") or (previous or {}).get("building")):
            raise NeedsUser(MESSAGES["missing_building"]) from None
        raise InvalidParameters("Invalid effective classroom query.") from None
    return values, list(decision.clear)

def date_evidence(question, *, today):
    text = normalize("NFKC", question)
    days = _dates(text, today)
    if (re.search(r"周末|未来|最近|\d+月\d+日|(?:到|至)\s*[？?。！!]*$|(?:之前|之后|以后|起至)|(?:^|\D)\d{4}[/年]\d", text)
            or len(days) == 1 and re.search(r"(?:从|自).{0,16}(?:起|开始)|(?:到|至)(?:的|什么时候|\s|[。？?！!]?$)", text)
            or len(days) > 2 or len(days) == 2 and
            (days[1] <= days[0] or not re.search(r"到|至|—|~", text))):
        raise NeedsUser(MESSAGES["ambiguous_date"])
    return (days[0] if days else None, days[1] if len(days) == 2 else None)


def local_classroom_decision(question, *, today, previous=None):
    text = normalize("NFKC", question).strip()
    slots = dict.fromkeys(ClassroomQuery.model_fields)
    clear = [key for key, pattern in _CLEARS.items() if re.search(pattern, text)]
    reason = None
    try:
        start, end = date_evidence(text, today=today)
        slots.update(start_date=start.isoformat() if start else None, end_date=end.isoformat() if end else None)
        if start is None and not ((previous or {}).get("start_date") or (previous or {}).get("date")):
            reason = "missing_date"
    except NeedsUser:
        reason = "ambiguous_date"
    remaining = _DATE_TOKEN.sub("", text)
    for key in clear:
        remaining = re.sub(_CLEARS[key], "", remaining)
    if "花江校区" in remaining:
        remaining = remaining.replace("花江校区", "")
    for label, units in _PERIODS.items():
        if label in remaining:
            if slots["units"] is not None:
                reason = "unsupported_conditions"
            slots["units"] = units
            remaining = remaining.replace(label, "")
    exact_period = re.search(r"(?<!\d)(1[0-2]|[1-9])\s*节", remaining)
    if exact_period and not slots["units"]:
        slots["units"] = [exact_period[1]]
        remaining = remaining.replace(exact_period[0], "", 1)
    building = re.search(r"([A-Za-z0-9一二三四五六七八九十甲乙丙丁\-]{1,8}(?:教学楼|号楼))", remaining)
    # Do not infer a building from free prose. Accept conventional A/B/number labels.
    if building and re.fullmatch(r"(?:[A-Za-z0-9一二三四五六七八九十甲乙丙丁\-]{1,8})(?:教学楼|号楼)", building[1]):
        slots["building"] = building[1]
        remaining = remaining.replace(building[1], "", 1)
    room = re.search(r"(?<![A-Za-z0-9])([A-Za-z]?\d{2,5})(?:教室|室)", remaining)
    if room:
        slots["room"] = room[1]
        remaining = remaining.replace(room[0], "", 1)
        if not slots["building"] and not (previous or {}).get("building"):
            reason = "missing_building"
    seats = re.search(r"(?<!\d)(\d{1,4})\s*(?:人|座)", remaining)
    if seats:
        slots["seats"] = int(seats[1])
        remaining = remaining.replace(seats[0], "", 1)
    remaining = re.sub(r"空闲教室|空教室|查询|看一下|查一下|查找|帮我|请问|有没有|请|还有|哪些|有吗|的|可用|自习|至少|容纳|改为|改成|换成|想找|找|查|到|至|只查|\s|[，。？、！?!.—~:：]", "", remaining)
    if remaining:
        reason = reason if reason == "ambiguous_date" else "unsupported_conditions"
    if any(slots[k] is not None for k in clear):
        reason = "unsupported_conditions"
        clear = []
    return ClassroomDecision(decision="needs_user" if reason else "ready", reason=reason,
                             query=ClassroomQuery(**slots), clear=clear)
