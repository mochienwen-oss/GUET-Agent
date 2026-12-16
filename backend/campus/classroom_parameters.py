"""Classroom decision and pre-handler validation for the existing campus tool."""
from datetime import date, timedelta
import re
from typing import Literal, get_args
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
    reason: Literal["missing_date", "ambiguous_date", "missing_building", "invalid_units",
                    "invalid_weekdays", "invalid_room_type", "unsupported_campus",
                    "unsupported_conditions"] | None = None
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
    "ambiguous_date": "日期或范围不明确，请提供具体日期，查日期范围时请写明起止。",
    "missing_building": "指定教室时，请同时提供所在教学楼。",
    "invalid_units": "节次或时段不明确，请用第3节、第3至5节，或上午等明确写法。",
    "invalid_weekdays": "指定的星期与日期不一致，或星期范围不明确，请核对查询日期。",
    "invalid_room_type": "请指定一种教室类型，例如普通、机房或专业实验室。",
    "unsupported_campus": "目前空教室只支持花江校区，未查询你指定的其他校区。",
    "unsupported_conditions": "有条件未能确认，本轮未查询。请明确日期、节次或时段、楼栋、教室类型等所需条件。",
}
_DATE_TOKEN = re.compile(
    r"(?<![0-9])[0-9]{4}(?:-[0-9]{1,2}-[0-9]{1,2}(?![0-9])|年[0-9]{1,2}月[0-9]{1,2}[日号])"
    r"|大后天|今天|今日|明天|后天|昨天|(?:本|这|下|上)(?:周|星期)[一二三四五六日天]"
)
_CLEARS = {
    "building": r"不限(?:楼栋|教学楼)|取消(?:楼栋|教学楼)限制",
    "room": r"不限教室(?:号)?|取消教室(?:号)?限制",
    "units": r"全天|不限(?:节次|时段)",
    "weekdays": r"不限(?:星期|周几)",
    "end_date": r"只查(?:当天|一天)|取消截止日期",
    "room_type": r"不限(?:教室类型|类型)",
    "seats": r"不限(?:座位数|人数|容量)",
}
_PERIODS = {"上午": ("1", "2", "3", "4"), "中午": ("5",),
            "下午": ("6", "7", "8", "9"), "晚上": ("10", "11", "12")}
_WEEKDAYS = {letter: n for n, letter in enumerate("一二三四五六日", 1)} | {"天": 7}
_ORDINALS = {letter: n for n, letter in enumerate("一二三四五六七八九", 1)}
_ORDINALS |= {"十": 10, "十一": 11, "十二": 12}
_RANGE = r"(?:到|至|[-–—~])"
_JOIN = rf"(?:{_RANGE}|、|,|以及|和|及|与)"
_UNIT_NUMBER = r"(?:[0-9]{1,2}(?![0-9])|十[一二]?|[一二三四五六七八九])"
_UNIT_PART = rf"(?:第\s*)?{_UNIT_NUMBER}"
_UNIT_TOKEN = re.compile(_UNIT_NUMBER)
_UNIT_GROUP = re.compile(
    rf"(?<![0-9]){_UNIT_PART}(?:\s*节)?(?:\s*{_JOIN}\s*{_UNIT_PART}(?:\s*节)?)*(?<=节)"
)
_DAY_PART = r"(?:周|星期|礼拜)[一二三四五六日天1-7]"
_DAY_TOKEN = re.compile(_DAY_PART)
_DAY_GROUP = re.compile(rf"{_DAY_PART}(?:\s*{_JOIN}\s*{_DAY_PART})*")
_TYPE_NAMES = "|".join(re.escape(v) for v in sorted(get_args(RoomType), key=len, reverse=True))
_TYPE_TOKEN = re.compile(rf"(?:教室类型|类型)?\s*(?:为|是)?\s*[:：]?\s*(?P<room_type>{_TYPE_NAMES})(?:教室(?!类型))?")
_OTHER_CAMPUS = re.compile(r"(?:尧山|金鸡岭|北海|其他|别的)校区")
_BUILDING = re.compile(r"((?:第)?[A-Za-z0-9一二三四五六七八九十甲乙丙丁-]{1,8}(?:教学楼|号楼))")
_ROOM = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]?[0-9]{2,5})(?:教室|室)")
_SEATS = re.compile(r"(?<![0-9])([0-9]{1,5})\s*(?:人|座)")
_FILLER = re.compile(
    r"空闲教室|空教室|查询|看一下|查一下|查找|帮我|请问|有没有|请|还有|哪些|有吗|的|可用|自习|"
    r"至少|容纳|改为|改成|换成|我想查|想找|找|查|只查|仅查|继续|那就|呢|"
    r"[\s,，。？、！?!.:：；;()（）]"
)


class _Unclear(ValueError):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def parse_classroom(raw):
    return parse_parameters(raw, ClassroomDecision)


def _calendar_date(token, today):
    if token[0].isdigit():
        a, b, c = re.findall(r"[0-9]+", token)
        return date(int(a), int(b), int(c))
    relative = {"昨天": -1, "今天": 0, "今日": 0, "明天": 1, "后天": 2, "大后天": 3}
    if token in relative:
        return today + timedelta(days=relative[token])
    week = {"本": 0, "这": 0, "上": -7, "下": 7}[token[0]]
    return today + timedelta(days=week + _WEEKDAYS[token[-1]] - 1 - today.weekday())


def _date_window(text, today):
    tokens = list(_DATE_TOKEN.finditer(text))
    without_dates = _DATE_TOKEN.sub("", text)
    if re.search(r"周末|未来|最近|[0-9]+月[0-9]+[日号]|[0-9]{4}[/年][0-9]", without_dates):
        raise _Unclear("ambiguous_date")
    if not tokens:
        return None, None, text
    first, last = tokens[0], tokens[-1]
    prefix, suffix = text[:first.start()], text[last.end():]
    if re.match(r"\s*(?:之前|之后|以前|以后|起至|起(?:$|[\s的查，。])|开始)", suffix):
        raise _Unclear("ambiguous_date")
    try:
        start = _calendar_date(first[0], today)
        if len(tokens) == 1:
            if (re.search(r"(?:从|自|截至|截止(?:到)?|直到|到|至)\s*$", prefix)
                    or re.match(r"\s*(?:到|至)\s*(?:$|[的。！？?！；])", suffix)):
                raise _Unclear("ambiguous_date")
            return start, None, prefix + suffix
        if len(tokens) != 2 or not re.fullmatch(rf"\s*{_RANGE}\s*", text[first.end():last.start()]):
            raise _Unclear("ambiguous_date")
        end = _calendar_date(last[0], today)
        if end < start:
            raise _Unclear("ambiguous_date")
    except (ValueError, OverflowError):
        raise _Unclear("ambiguous_date") from None
    return start, end, re.sub(r"(?:从|自)\s*$", "", prefix) + suffix


# Classroom calendars may select exact weekdays. The course resolver below
# deliberately keeps its existing two-date contract.
_WEEK_PREFIX = r"[本这下上](?:周|星期)"
_WEEK_VALUE = r"(?:[一二三四五六日天]|[1-7](?![0-9]))"
_WEEK_LIST = re.compile(
    rf"(?P<prefix>{_WEEK_PREFIX})\s*(?P<days>{_WEEK_VALUE}(?:\s*[、,]\s*{_WEEK_VALUE})*)"
)
_WEEK_VALUE_TOKEN = re.compile(_WEEK_VALUE)
_BARE_WEEK = re.compile(_WEEK_PREFIX)
_UNFINISHED_WEEK_LIST = re.compile(
    r"\s*(?:、|,(?=\s*(?:[、,0-9一二三四五六日天第]|$))|[0-9一二三四五六日天]|"
    r"(?:和|与|及|或|[/;；|.。:])\s*(?:[0-9一二三四五六日天]|下周|本周|上周|这周))"
)
_RELATIVE_APPROXIMATION = re.compile(r"\s*(?:左右|前后|之前|之后|以前|以后|起|开始)")


def _classroom_date_window(text, today):
    """Return a calendar window, exact weekday IDs if any, and untouched options."""
    matches = list(_WEEK_LIST.finditer(text))
    special = []
    for match in matches:
        suffix = text[match.end():]
        if (_UNFINISHED_WEEK_LIST.match(suffix) or _RELATIVE_APPROXIMATION.match(suffix)
                or re.match(r"\s*[节号日]", suffix)
                or (re.match(rf"\s*{_RANGE}", suffix)
                    and not re.match(rf"\s*{_RANGE}\s*(?:{_DATE_TOKEN.pattern})", suffix))):
            raise _Unclear("ambiguous_date")
        days = _WEEK_VALUE_TOKEN.findall(match["days"])
        if len(days) > 1 or days[0].isascii() or match.start("days") != match.end("prefix"):
            special.append((match, days))
    if not special:
        start, end, remaining = _date_window(text, today)
        if (_BARE_WEEK.search(remaining) or any(
                _RELATIVE_APPROXIMATION.match(text[m.end():]) for m in _DATE_TOKEN.finditer(text))):
            raise _Unclear("ambiguous_date")
        return start, end, None, remaining

    if len(special) != 1 or len(matches) != 1:
        raise _Unclear("ambiguous_date")
    match, tokens = special[0]
    prefix, suffix = text[:match.start()], text[match.end():]
    if (re.search(r"(?:从|自|截至|截止(?:到)?|直到|到|至)\s*$", prefix)
            or re.match(rf"\s*{_RANGE}", suffix)):
        raise _Unclear("ambiguous_date")
    remaining = prefix + " " + suffix
    other_start, _, _ = _date_window(remaining, today)
    if other_start or _BARE_WEEK.search(remaining) or _DAY_TOKEN.search(remaining):
        raise _Unclear("ambiguous_date")
    days = sorted(_weekday(token) for token in tokens)
    if len(days) != len(set(days)):
        raise _Unclear("ambiguous_date")
    week = {"本": 0, "这": 0, "上": -7, "下": 7}[match["prefix"][0]]
    try:
        monday = today + timedelta(days=week - today.weekday())
        start = monday + timedelta(days=days[0] - 1)
        if len(days) == 1:
            return start, None, None, remaining
        return start, monday + timedelta(days=days[-1] - 1), list(map(str, days)), remaining
    except OverflowError:
        raise _Unclear("ambiguous_date") from None


def date_evidence(question, *, today):
    """Explicit current-turn dates, resolved against the server's Beijing day."""
    try:
        start, end, _ = _date_window(normalize("NFKC", question), today)
        return start, end
    except _Unclear as error:
        raise NeedsUser(MESSAGES[error.reason]) from None


def _ordered_filter(text, group, token, number, maximum, reason):
    values = []
    def consume(match):
        options = list(token.finditer(match[0]))
        last = None
        for entry in options:
            value = number(entry[0])
            if not 1 <= value <= maximum:
                raise _Unclear(reason)
            join = "" if last is None else match[0][last.end():entry.start()].replace("节", "").replace("第", "").strip()
            if last is not None and re.fullmatch(_RANGE, join):
                previous = number(last[0])
                if value < previous:
                    raise _Unclear(reason)
                values.extend(range(previous + 1, value + 1))
            else:
                values.append(value)
            last = entry
        return ""
    remaining = group.sub(consume, text)
    return [str(value) for value in dict.fromkeys(values)] or None, remaining


def _units(token):
    return int(token) if token.isascii() and token.isdecimal() else _ORDINALS[token]


def _weekday(token):
    return int(token[-1]) if token[-1].isascii() and token[-1].isdecimal() else _WEEKDAYS[token[-1]]


def _take_single(text, pattern, name, reason):
    matches = list(pattern.finditer(text))
    if len(matches) > 1:
        raise _Unclear(reason)
    if not matches:
        return None, text
    match = matches[0]
    return match[name], text[:match.start()] + text[match.end():]


def is_classroom_option_reply(question):
    text = normalize("NFKC", question).strip().rstrip("？?。呢").strip()
    return bool(_UNIT_GROUP.fullmatch(text) or _DAY_GROUP.fullmatch(text) or text in _PERIODS)


def local_classroom_decision(question, *, today, previous=None):
    """Recognize supported options locally; never drop an unreadable restriction."""
    if not isinstance(question, str) or not question.strip() or len(question) > 400:
        return ClassroomDecision(decision="needs_user", reason="unsupported_conditions")
    text = normalize("NFKC", question).strip()
    slots = {}
    clear = []
    try:
        if _OTHER_CAMPUS.search(text):
            raise _Unclear("unsupported_campus")
        start, end, calendar_weekdays, remaining = _classroom_date_window(text, today)
        slots.update(start_date=start.isoformat() if start else None, end_date=end.isoformat() if end else None)
        for key, pattern in _CLEARS.items():
            if re.search(pattern, remaining):
                clear.append(key)
                remaining = re.sub(pattern, "", remaining)
        remaining = remaining.replace("花江校区", "")
        periods = [period for period in _PERIODS if period in remaining]
        if len(periods) > 1:
            raise _Unclear("invalid_units")
        if periods:
            remaining = remaining.replace(periods[0], "")
        units, remaining = _ordered_filter(remaining, _UNIT_GROUP, _UNIT_TOKEN, _units, 12, "invalid_units")
        if periods:
            allowed = _PERIODS[periods[0]]
            if units is not None and not set(units).issubset(allowed):
                raise _Unclear("invalid_units")
            units = units or list(allowed)
        slots["units"] = units
        weekdays, remaining = _ordered_filter(remaining, _DAY_GROUP, _DAY_TOKEN, _weekday, 7, "invalid_weekdays")
        slots["weekdays"] = calendar_weekdays or weekdays
        room_type, remaining = _take_single(remaining, _TYPE_TOKEN, "room_type", "invalid_room_type")
        slots["room_type"] = room_type
        if re.search(r"教室类型|类型", remaining):
            raise _Unclear("invalid_room_type")
        remaining = re.sub(r"(?:教室号|室号)\s*[:：]?\s*([A-Za-z]?[0-9]{2,5})(?![0-9])",
                           lambda match: match[1] + "室", remaining)
        for field, pattern in (("building", _BUILDING), ("room", _ROOM), ("seats", _SEATS)):
            value, remaining = _take_single(remaining, pattern, 1, "unsupported_conditions")
            slots[field] = int(value) if field == "seats" and value is not None else value
        if any(slots.get(key) is not None for key in clear):
            raise _Unclear("unsupported_conditions")
        if _FILLER.sub("", remaining):
            raise _Unclear("unsupported_conditions")
        if slots["room"] and not (slots["building"] or (previous or {}).get("building") or
                                   (previous or {}).get("building_id")):
            raise _Unclear("missing_building")
        if start is None and not ((previous or {}).get("start_date") or (previous or {}).get("date")):
            return ClassroomDecision(decision="needs_user", reason="missing_date",
                                     query=ClassroomQuery.model_validate(slots, strict=True), clear=clear)
        return ClassroomDecision(decision="ready", query=ClassroomQuery.model_validate(slots, strict=True), clear=clear)
    except _Unclear as error:
        return ClassroomDecision(decision="needs_user", reason=error.reason)
    except ValidationError:
        return ClassroomDecision(decision="needs_user", reason="unsupported_conditions")


def prepare_classroom(decision, question, *, today, previous=None):
    if decision.decision == "needs_user":
        raise NeedsUser(MESSAGES[decision.reason])
    reference = local_classroom_decision(question, today=today, previous=previous)
    if reference.decision == "needs_user":
        raise NeedsUser(MESSAGES[reference.reason])
    values = decision.query.model_dump(exclude_none=True)
    expected = reference.query.model_dump(exclude_none=True)
    for field, reason in (("start_date", "ambiguous_date"), ("end_date", "ambiguous_date"),
                          ("units", "invalid_units"), ("weekdays", "invalid_weekdays")):
        if values.get(field) != expected.get(field):
            raise NeedsUser(MESSAGES[reason])
    if values != expected or set(decision.clear) != set(reference.clear):
        raise InvalidParameters("A stated classroom filter or clear was omitted or changed.")

    _, clear = _normalized_classroom(reference, previous=previous)
    return values, clear


def normalize_classroom_query(decision: ClassroomDecision, *, previous=None) -> dict:
    """Validate an already-resolved local decision without rereading the question."""
    effective, _ = _normalized_classroom(decision, previous=previous)
    return effective


def _normalized_classroom(decision, *, previous=None):
    from campus.tool import _normalize

    if decision.decision == "needs_user":
        raise NeedsUser(MESSAGES[decision.reason])
    values = decision.query.model_dump(exclude_none=True)
    clear = list(decision.clear)
    if previous and "start_date" in values and "end_date" not in values:
        # A newly stated single date replaces the previous range, not its room/slot filters.
        for key in ("end_date", "weekdays"):
            if key not in values and previous.get(key) is not None and key not in clear:
                clear.append(key)
    try:
        effective = _normalize(values, previous, clear)
        if effective is None:
            raise NeedsUser(MESSAGES["missing_date"])
        collected = {key: effective.get(key) for key in ClassroomQuery.model_fields}
        validated = ClassroomQuery.model_validate(collected, strict=True)
        start = iso_date(validated.start_date)
        end = iso_date(validated.end_date) if validated.end_date else start
        if (end - start).days > 31:
            raise NeedsUser("每次最多查询 32 个自然日，请缩小日期范围。")
        if validated.weekdays is not None and not any(
                str((start + timedelta(days=offset)).isoweekday()) in validated.weekdays
                for offset in range((end - start).days + 1)):
            raise NeedsUser(MESSAGES["invalid_weekdays"])
    except NeedsUser:
        raise
    except (ValidationError, ValueError, TypeError):
        if values.get("room") and not (values.get("building") or (previous or {}).get("building")
                                       or (previous or {}).get("building_id")):
            raise NeedsUser(MESSAGES["missing_building"]) from None
        raise InvalidParameters("Invalid effective classroom query.") from None
    return effective, clear
