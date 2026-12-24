"""Deterministic, versioned selection for the existing private course tool."""
import re
from datetime import timedelta
from unicodedata import normalize

from pydantic import ValidationError, model_validator

from campus.classroom_parameters import date_evidence
from campus.parameter_contract import InvalidParameters, NeedsUser, Parameters, iso_date


class CourseSelectionV1(Parameters):
    refresh: bool = False
    start_date: str | None = None
    end_date: str | None = None

    @model_validator(mode="after")
    def dates(self):
        start = iso_date(self.start_date) if self.start_date is not None else None
        end = iso_date(self.end_date) if self.end_date is not None else start
        if end and (not start or end < start or end - start > timedelta(days=31)):
            raise ValueError("Invalid course date range.")
        return self


_CLARIFY = "请明确想查的日期（如明天、下周一或 YYYY-MM-DD），或说明要查看本学期课表。"
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}|大后天|今天|今日|明天|后天|昨天|(?:本|这|下|上)(?:周|星期)[一二三四五六日天]")
_WEEK = re.compile(r"(本|这|下|上)(?:周|星期)(?![一二三四五六日天])")
_NEGATIVE = re.compile(r"(?:不要|别|不用|不必|无需|不)(?:重新)?(?:同步|刷新|更新)")
_REFRESH = re.compile(r"^(?:请|帮我|给我|马上|现在|重新|手动|\s)*(?:同步|刷新|更新)(?:一下)?(?:我的?|本人)?(?:课表|课程表)")
_TEXT = re.compile(r"课程表|课表|我的课(?!表)|上什么课|有什么课|有没有课|有课吗|上课安排|课程安排|上课|看一下|查一下|查阅|查询|查看|显示|给我|帮我|告诉我|请问|请|本人|我的?|本学期|这学期|整个学期|全学期|到|至|的|呢|呀|吧|看|查|[，。！？、：,!?~—\s]")


def course_arguments(question, *, today):
    """Parse only the requested date range and an explicit refresh action."""
    if not isinstance(question, str) or not question.strip() or len(question) > 400:
        raise InvalidParameters("Invalid course request.")
    text = normalize("NFKC", question).strip()
    refresh = not _NEGATIVE.search(text) and bool(_REFRESH.match(text))
    inspection = _NEGATIVE.sub("", text)
    if refresh:
        inspection = _REFRESH.sub("课表", inspection, count=1)
    inspection = inspection.replace("今日", "今天")
    weeks = list(_WEEK.finditer(inspection))
    start, end = date_evidence(inspection, today=today)
    if weeks:
        if len(weeks) != 1 or start is not None or re.search(r"(?:到|至|~|—)", inspection):
            raise NeedsUser(_CLARIFY)
        offset = {"上": -7, "本": 0, "这": 0, "下": 7}[weeks[0][1]]
        start = today + timedelta(days=offset - today.weekday())
        end = start + timedelta(days=6)
    if _TEXT.sub("", _DATE.sub("", _WEEK.sub("", inspection))):
        raise NeedsUser(_CLARIFY)
    if start and re.search(r"(?:到|至|~|—)", inspection) and end is None:
        raise NeedsUser(_CLARIFY)
    try:
        params = CourseSelectionV1.model_validate(
            {"refresh": refresh, "start_date": start.isoformat() if start else None,
             "end_date": end.isoformat() if end else None}, strict=True)
    except ValidationError:
        raise NeedsUser(_CLARIFY) from None
    return params.model_dump(exclude_none=True)


def _display(value, limit):
    if not isinstance(value, str):
        return ""
    plain = "".join(ch if ch.isprintable() else " " for ch in value).strip()[:limit]
    return re.sub(r"([\\<>[\]()*_\x60|])", r"\\\1", plain)


def interpret_course_result(result):
    """Single source for displayed facts, read status, and downstream conditions."""
    if not isinstance(result, dict) or result.get("status") != "success":
        err = result.get("error") if isinstance(result, dict) else None
        if isinstance(err, dict) and err.get("code") == "school_login_required":
            return "学校会话已失效，请重新登录后查询课表。", "needs_user", None
        return "课表查询未完成，暂时无法确认课程安排。", "not_verified", None
    data = result.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("activities"), list):
        return "课表数据不完整，暂时无法确认课程安排。", "not_verified", None
    rows = data["activities"]
    missing_coverage = bool(data.get("warning") or data.get("warnings") or data.get("scope_note") or data.get("unplaced"))
    period = data.get("date_range")
    semester = data.get("semester")
    if isinstance(period, dict):
        try:
            start, end = (iso_date(period[key]) for key in ("start_date", "end_date"))
            first, last = (iso_date(semester[key]) for key in ("startDate", "endDate"))
            missing_coverage |= not first <= start <= end <= last
        except (ValueError, KeyError, TypeError):
            missing_coverage = True
    else:
        missing_coverage |= not isinstance(semester, dict) or not semester.get("id")
    lines = []
    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            missing_coverage = True
            continue
        name = _display(row.get("courseName"), 90)
        if not name:
            missing_coverage = True
            continue
        time, room = _display(row.get("startTime"), 12), _display(row.get("room"), 50)
        dates = row.get("dates")
        day = _display(dates[0], 10) if isinstance(dates, list) and dates else ""
        missing_coverage |= row.get("date_filter_unknown") is True
        if idx < 12:
            lines.append("- " + "，".join(filter(None, (day, time, name, room))))
    if len(rows) > 12:
        lines.append("仅列出前 12 条，完整安排请查看课表。")
    if missing_coverage:
        lines.append("当前结果未覆盖全部查询范围或课表信息，不能据此断言无课。")
    if not lines:
        return "所返回课表在查询范围内没有课程安排。", "verified", False
    return ("课表结果：\n" + "\n".join(lines),
            "not_verified" if missing_coverage else "verified",
            None if missing_coverage else bool(rows))


def render_course_result(result):
    return interpret_course_result(result)[0]
