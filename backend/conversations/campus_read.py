"""Model-free reads through the desktop's authenticated student services."""
import re
from core.errors import ApiError


def _error(error):
    if error.status_code==403:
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


def _alert_result(values, states, requested, unread_only, view, observed):
    """Answer from the fetched batch, not from an assumed platform-wide total."""
    labels = {'notification': '通知', 'bulletin': '公告', 'todo': '待办'}
    facts, lines = {}, []
    for source in requested:
        label = labels[source]
        state = states.get(source) if isinstance(states, dict) else None
        raw = values.get(source) if isinstance(values, dict) else None
        fact = facts[source] = {"status": state, "fetched": None, "matched": None,
                                "unknown": 0, "displayed": 0, "truncated": False}
        if state != "ok" or not isinstance(raw, (list, tuple)):
            if state == "ok":
                fact["status"] = "invalid"
            reason = {"denied": "教学平台未授予读取权限", "needs_login": "请重新登录",
                      "needs_mfa": "请先在铃铛完成教学平台验证"}.get(state, "不能判断是否有记录")
            lines.append(f"{label}未能读取，{reason}。")
            continue
        fact["fetched"] = len(raw)
        # Bulletins and tasks do not report read status; absence of this field
        # is not 'read'. Never substitute a different source to fill the gap.
        if unread_only and source != "notification":
            fact["status"] = "unsupported_filter"
            lines.append(f"{label}来源不提供已读状态，无法核实未读数量。")
            continue
        matches, unknown = [], 0
        for item in raw:
            if not isinstance(item, dict) or item.get("source", source) != source:
                unknown += 1
                continue
            if unread_only and type(item.get("unread")) is not bool:
                unknown += 1
                continue
            if unread_only and not item["unread"]:
                continue
            name = _plain(item.get("title"))
            if not name:
                unknown += 1
                continue
            flag = item.get("unread")
            mark = ("未读 · " if flag else "已读 · ") if source == "notification" and type(flag) is bool else ""
            matches.append(mark + name)
        titles = matches[:5] if view == "list" else []
        fact.update(matched=len(matches), unknown=unknown, displayed=len(titles),
                    truncated=view == "list" and len(matches) > len(titles))
        if unknown:
            fact["status"] = "partial"
        qualifier = "未读" if unread_only else ""
        if unknown:
            summary = f"本批{label}中已核实{qualifier} {len(matches)} 条，另有 {unknown} 条无法判断。"
        elif not matches:
            summary = f"本次没有查到{qualifier}{label}（仅限本批返回的 {len(raw)} 条）。"
        else:
            summary = f"{label}：本批取回 {len(raw)} 条，{'其中未读' if unread_only else '符合条件'} {len(matches)} 条。"
        if fact["truncated"]:
            summary += f"仅显示前 {len(titles)} 条。"
        lines.append(summary)
        lines.extend("- " + name for name in titles)
    if observed is not None:
        observed["sources"] = facts
    all_status = {fact["status"] for fact in facts.values()}
    if all_status == {"ok"}:
        status = "verified"
    elif all_status <= {"needs_login", "denied", "needs_mfa"}:
        status = "needs_user"
    elif all_status.isdisjoint({"ok", "partial"}):
        status = "not_verified"
    else:
        status = "partial"
    return "\n".join(lines), status


def _bound_dates(result, args):
    """Only dated rows in the requested window can be reported as matches."""
    from campus.parameter_contract import iso_date
    if not args.get("start_date") or not isinstance(result, dict) or result.get("status") != "success":
        return result
    data = result.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("activities"), list):
        return result
    start = iso_date(args["start_date"])
    end = iso_date(args.get("end_date") or args["start_date"])
    actual = data.get("date_range")
    uncertain = (not isinstance(actual, dict) or actual.get("start_date") != start.isoformat()
                 or actual.get("end_date") != end.isoformat())
    kept = []
    for row in data["activities"]:
        if not isinstance(row, dict) or not isinstance(row.get("dates"), list) or not row["dates"]:
            uncertain = True
            continue
        days = set()
        for value in row["dates"]:
            try:
                day = iso_date(value)
            except ValueError:
                uncertain = True
                continue
            if start <= day <= end:
                days.add(day.isoformat())
            else:
                uncertain = True
        if days:
            kept.append({**row, "dates": sorted(days)})
    return {**result, "data": {**data, "warning": bool(data.get("warning") or uncertain), "activities": kept}}


def local_business_read(intent, question, course, alerts, *, today=None, period=None, time_band=None, alert_sources=None, arguments=None, observed=None, unread_only=False, view='list'):
    from agent.orchestration.campus_parameter_flow import campus_today
    from campus.course_parameters import course_arguments, interpret_course_result
    from campus.parameter_contract import InvalidParameters, NeedsUser

    try:
        if intent == 'schedule':
            args = arguments if arguments is not None else course_arguments(question, today=today if today is not None else campus_today())
            result = _bound_dates(course(args), args)
            if period is not None or time_band is not None:
                result = _filter_course(result, period, time_band)
            text, status, has_courses = interpret_course_result(result)
            if observed is not None and has_courses is not None:
                observed["has_courses"] = has_courses
            return text, status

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
        if type(unread_only) is not bool or view not in ("list", "count"):
            return '无效的通知筛选条件；本次没有读取记录。', 'needs_user'
        try:
            values, sources = alerts(requested)
        except ApiError as error:
            # The portal may challenge before any source is fetched. Preserve the
            # affected scopes for the next action, without recording zero counts.
            from campus.portal.tronclass import read_error_state
            if observed is not None:
                observed['sources'] = {source: {'status': read_error_state(error)} for source in requested}
            return _error(error)
        return _alert_result(values, sources, requested, unread_only, view, observed)
    except NeedsUser as error:
        return str(error), 'needs_user'
    except InvalidParameters:
        return '查询条件无效，请说明想查的日期或业务。', 'needs_user'
    except ApiError as error:
        return _error(error)
