"""Campus email candidates derived from the existing school read interfaces."""
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
import re

from pydantic import BaseModel

from core.errors import ApiError
from notifications.mail import BEIJING, local_time, utcnow
from portal import tronclass

EXAM_PORTAL = "https://bkjwtest.guet.edu.cn/student/for-std/course-table"
_EXAM = re.compile(r"考试|补考")
_EXAM_NEGATED = re.compile(r"(?:无|没有|免|取消|不(?:组织|安排|参加|进行)?)\s*(?:期末)?(?:考试|补考)")
_EXAM_POLICY = re.compile(r"(?:考核|考评|考试)\s*(?:方式|形式|类型)\s*(?:为|是|[:：])?\s*(?:期末)?(?:考试|笔试|机试|闭卷|开卷)?[。；;\s]*$")
_DAY = re.compile(r"(?<!\d)(?:(?P<year>20\d{2})\s*(?:年|[-./])\s*)?"
                  r"(?P<month>\d{1,2})\s*(?:月|[-./])\s*(?P<day>\d{1,2})(?!\d|\s*[节周])(?:\s*[日号])?")
_TIME = re.compile(r"(?P<hour>[01]?\d|2[0-3])[:：](?P<minute>[0-5]\d)")


def as_utc(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return parsed.replace(tzinfo=None) if parsed.tzinfo is None else parsed.astimezone(UTC).replace(tzinfo=None)


def portal_events(source, items, enabled_at, now):
    events = []
    for item in items:
        source_id = str(item.get("id") or "")
        if not source_id or source_id.endswith("-None"):
            continue
        when, due = item.get("at"), item.get("due")
        if source == "notification" and enabled_at and (as_utc(when) or datetime.min) < enabled_at:
            continue
        if source == "todo" and (as_utc(due) or datetime.max) <= now:
            continue
        events.append({
            "source": source, "source_id": source_id, "title": item["title"],
            "course": item.get("course_name"), "when": when if source == "notification" else None,
            "due": due, "url": item.get("url"),
        })
    return events


def school_error_status(error):
    return "needs_login" if error.status_code in (401, 403, 428) else "failed"


def read_portal_events(session_token, enabled_at, now, *, selected=("notification", "todo")):
    sources = {}
    for source, fetch, normalize in (
        ("notification", lambda token: tronclass.raw_notifications(token, limit=50), tronclass.notification_item),
        ("todo", tronclass.raw_todos, tronclass.todo_item),
    ):
        if source not in selected:
            continue
        try:
            rows = [normalize(item) for item in fetch(session_token)]
            sources[source] = ("ok", portal_events(source, rows, enabled_at, now))
        except ApiError as error:
            sources[source] = (school_error_status(error), [])
    return sources


def _calendar_date(text):
    try:
        return date.fromisoformat(str(text)[:10])
    except ValueError:
        return None


def _exam_date(text, first, last, today):
    day = _DAY.search(text)
    if not day:
        return None, None
    years = ([int(day["year"])] if day["year"] else
             list(range(first.year, last.year + 1)) if first and last else [today.year])
    try:
        days = [date(year, int(day["month"]), int(day["day"])) for year in years]
    except ValueError:
        return None, None
    chosen = next((value for value in days if (not first or value >= first)
                   and (not last or value <= last)), None)
    if not chosen:
        return None, None
    clock = _TIME.search(text, day.end())
    explicit = time(int(clock["hour"]), int(clock["minute"])) if clock else None
    return chosen, explicit


def extract_exam_events(table, now):
    term = table.get("semester") or {}
    if not term.get("id"):
        return []
    first, last = _calendar_date(term.get("startDate")), _calendar_date(term.get("endDate"))
    local_now = local_time(now)
    if last and last < local_now.date():
        return []

    lessons = {}
    by_name = defaultdict(set)
    for row in [*(table.get("activities") or []), *(table.get("unplaced") or [])]:
        name = row.get("courseName") or row.get("name")
        identity = row.get("lessonId") or row.get("courseCode") or row.get("code") or name
        if not identity or not name:
            continue
        key = str(identity)
        course = lessons.setdefault(key, {"name": name, "hints": set(), "marked": False})
        by_name[name].add(key)
        course["marked"] |= row.get("isExam") is True
        if row.get("examTime"):
            course["hints"].add("考试时间 " + str(row["examTime"]))
        if row.get("lessonRemark"):
            course["hints"].add(row["lessonRemark"])

    for row in table.get("courseRemarks") or []:
        name, remark = row.get("courseName"), row.get("remark")
        if not name or not remark:
            continue
        keys = by_name[name]
        if row.get("lessonId"):
            key = str(row["lessonId"])
        elif len(keys) <= 1:
            key = next(iter(keys), name)
        else:
            continue
        lessons.setdefault(key, {"name": name, "hints": set(), "marked": False})["hints"].add(remark)

    events = []
    for key, course in lessons.items():
        name = course["name"]
        hints = [hint for hint in sorted(course["hints"])
                 if _EXAM.search(hint) and not _EXAM_NEGATED.search(hint) and not _EXAM_POLICY.fullmatch(hint.strip())]
        marked = course["marked"] or (bool(_EXAM.search(name)) and not _EXAM_NEGATED.search(name))
        if not marked and not hints:
            continue
        dated = {}
        for hint in hints:
            day, clock = _exam_date(hint, first, last, local_now.date())
            if day:
                dated.setdefault((day, clock), hint)
        options = [(day, clock, hint) for (day, clock), hint in dated.items()] or [(None, None, None)]
        for index, (day, clock, hint) in enumerate(sorted(options, key=lambda row: (row[0] or date.max, row[1] or time.max))):
            when = datetime.combine(day, clock, BEIJING) if day and clock else None
            expiration_day = day or last
            expiry = (when or datetime.combine(expiration_day + timedelta(days=1), time.min, BEIJING)
                      if expiration_day else None)
            if expiry and expiry <= local_now:
                continue
            detail = hint if when else (
                f"{day:%m月%d日}，时间待教务确认" if day else "时间待教务确认")
            events.append({
                "source": "exam", "source_id": f"{term['id']}:{key}" + (f":{index}" if index else ""),
                "title": name + (" · 考试" if not _EXAM.search(name) else ""), "course": name,
                "when": when.isoformat() if when else None, "due": None,
                "expires_at": expiry.isoformat() if expiry else None, "detail": detail, "url": EXAM_PORTAL,
            })
    return events


def read_exams(user_id, token, now):
    from routers.campus_schedule import synchronize_course_table

    try:
        table = synchronize_course_table(user_id, token, persist=False)
    except ApiError as error:
        return school_error_status(error), []
    return "ok", extract_exam_events(table, now)


class CampusAlertArgs(BaseModel):
    model_config = {"extra": "forbid"}


def read_campus_alerts(runtime_context):
    now = utcnow()
    token = runtime_context.session_token
    sources = read_portal_events(token, None, now)
    sources["exam"] = read_exams(runtime_context.user_id, token, now)
    status = {source: result[0] for source, result in sources.items()}
    return {
        "status": "success" if "ok" in status.values() else "needs_user",
        "data": {"sources": status, "events": [
            {name: value for name, value in event.items() if name != "expires_at"}
            for _, events in sources.values() for event in events
        ]},
    }
