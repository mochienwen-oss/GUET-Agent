"""Model-free reads through the desktop's authenticated student services."""
import re
from core.errors import ApiError


def _error(error):
    if error.status_code==403 and error.message=='portal_resource_denied':
        return '教学平台没有授予这一项记录的读取权限，本次没有读取该项数据。', 'needs_user'
    if error.message == 'portal_mfa_required':
        return '教学平台需要单独验证。请从右上角铃铛完成验证，再来查询。', 'needs_user'
    if error.status_code in (401, 403, 428):
        return '学校或教学平台登录已失效，请重新登录后再查。', 'needs_user'
    if error.message == 'portal_origin_unavailable':
        return '暂时无法连接教学平台，本轮没有读到记录。', 'not_verified'
    return '本次读取失败，暂时无法确认是否有数据。', 'not_verified'


def _plain(value):
    if not isinstance(value, str):
        return ''
    from campus.course_parameters import _display
    return _display(value, 140)


def _filter_course(result, period, time_band):
    if not isinstance(result, dict) or result.get("status") != "success":
        return result
    data = result.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("activities"), list):
        return result
    matches, unknown = [], False
    for row in data["activities"]:
        if not isinstance(row, dict):
            unknown = True
            continue
        first, last = row.get("startUnit"), row.get("endUnit")
        if period is not None:
            if type(first) is not int or type(last) is not int or not 1 <= first <= last:
                unknown = True
                continue
            if not first <= period <= last:
                continue
        if time_band is not None:
            at = row.get("startTime")
            if not isinstance(at, str) or not re.fullmatch(r"(?:[01]?[0-9]|2[0-3]):[0-5][0-9]", at):
                unknown = True
                continue
            hour = int(at.split(":")[0])
            band = "morning" if hour < 12 else "noon" if hour < 14 else "afternoon" if hour < 18 else "evening"
            if band != time_band:
                continue
        matches.append(row)
    return {**result, "data": {**data, "activities": matches, "warning": data.get("warning") or unknown}}


def local_business_read(intent, question, course, alerts, *, today=None, period=None, time_band=None, alert_sources=None, arguments=None, observed=None):
    from agent.orchestration.campus_parameter_flow import campus_today
    from campus.course_parameters import course_arguments, render_course_result
    from campus.parameter_contract import InvalidParameters, NeedsUser

    try:
        if intent == 'schedule':
            args = arguments if arguments is not None else course_arguments(question, today=today if today is not None else campus_today())
            result = course(args)
            if period is not None or time_band is not None:
                result = _filter_course(result, period, time_band)
            data = result.get("data") if isinstance(result, dict) else None
            verified = (isinstance(result, dict) and result.get("status") == "success"
                        and isinstance(data, dict) and isinstance(data.get("activities"), list)
                        and not data.get("warning"))
            if observed is not None and verified and not (data.get("warnings") or data.get("unplaced") or data.get("scope_note")):
                observed["has_courses"] = bool(data["activities"])
            return render_course_result(result), "verified" if verified else "not_verified"

        if intent != 'campus_alerts':
            return '未开放此查询。', 'not_executed'
        if re.search(r'考试|补考|考场', question):
            return '当前聊天未接通考试安排，请到教务系统核实；本轮未读取考试数据。', 'not_executed'
        from conversations.campus_router import ALERT_SOURCES, alert_scope
        # The selected scope is authoritative. Legacy callers without a scope
        # may resolve named sources once; an empty/invalid scope never broadens.
        requested = alert_scope(question) if alert_sources is None else alert_sources
        if (not isinstance(requested, tuple) or not requested
                or any(not isinstance(s, str) or s not in ALERT_SOURCES for s in requested)
                or len(set(requested)) != len(requested)):
            return '请明确要读取教学通知、公告还是待办；本次没有读取记录。', 'needs_user'
        values, sources = alerts(requested)
        labels = {'notification': '通知', 'bulletin': '公告', 'todo': '待办'}
        lines = []
        for source in requested:
            title = labels[source]
            if sources.get(source) != 'ok':
                lines.append(f'{title}未能读取，不能判断是否有记录。')
                continue
            rows = [name for item in values.get(source, ()) if (name := _plain(item.get("title")))]
            if rows:
                lines.append(f'{title}：')
                lines.extend('- ' + x for x in rows[:5])
            else:
                lines.append(f'本次没有查到{title}。')
        return '\n'.join(lines), 'verified' if all(sources.get(x) == 'ok' for x in requested) else 'partial'
    except NeedsUser as error:
        return str(error), 'needs_user'
    except InvalidParameters:
        return '查询条件无效，请说明想查的日期或业务。', 'needs_user'
    except ApiError as error:
        return _error(error)
