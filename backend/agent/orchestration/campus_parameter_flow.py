"""Guarded classroom conditions in the existing authenticated chat workflow."""
from datetime import datetime
import json
from zoneinfo import ZoneInfo

from agent.core.request_control import check_cancelled
from campus.classroom_parameters import MESSAGES, local_classroom_decision, normalize_classroom_query
from campus.parameter_contract import InvalidParameters, NeedsUser
from core.errors import ApiError

def campus_today():
    return datetime.now(ZoneInfo("Asia/Shanghai")).date()


def _no_dispatch(status, code, detail):
    return {"status": status, "error": {"code": code, "detail": detail}}


def classroom_step(turn, execute):
    """Resolve one authorized turn once, then reuse the original read-only campus tool."""
    from application.desktop_full import current

    name = "start_campus_service"
    try:
        if turn is None or turn.recheck_school is None:
            raise ApiError(428, "school_session_required")
        check_cancelled()
        turn.recheck_school()
        profile = current()
        if profile and profile.audit:
            print('{"kind":"classroom_date_binding"}', flush=True)
        inherited = json.loads(turn.pending_filters) if turn.pending_filters is not None else None
        reference = local_classroom_decision(turn.question, today=turn.today, previous=inherited)
        if reference.decision != "ready":
            reply = _no_dispatch("needs_user", "clarification", MESSAGES[reference.reason])
            if reference.reason == "missing_date":
                # Preserve safe filters, explicit clears, and building/room dependency.
                updated = reference.query.model_dump(exclude_none=True)
                carry = dict(inherited or {})
                for key in reference.clear:
                    carry.pop(key, None)
                if "building" in reference.clear or ("building" in updated and "room" not in updated):
                    carry.pop("room", None)
                reply["_pending"] = {**carry, **updated}
            return name, reply, False
        normalized = normalize_classroom_query(reference, previous=inherited)
        check_cancelled()
        turn.recheck_school()
        check_cancelled()
    except NeedsUser as error:
        return name, _no_dispatch("needs_user", "clarification", str(error)), False
    except ApiError:
        return name, _no_dispatch("needs_user", "school_session_required",
                                  "\u8bf7\u5148\u7528\u5b66\u6821\u8d26\u53f7\u767b\u5f55\uff0c\u518d\u53d1\u8d77\u65b0\u67e5\u8be2\u3002"), False
    except (InvalidParameters, ValueError, TypeError):
        return name, _no_dispatch("error", "invalid_args",
                                  "\u67e5\u8be2\u6761\u4ef6\u672a\u901a\u8fc7\u6821\u9a8c\uff0c\u672a\u67e5\u8be2\u6559\u52a1\u7cfb\u7edf\u3002"), False

    query = {key: normalized[key] for key in type(reference.query).model_fields if key in normalized}
    return name, execute(name, {"service": "empty_classroom", "query": query}), True


def course_step(question, execute):
    """Validate local intent and reuse the existing private read; no prompt or second model call."""
    from campus.course_parameters import course_arguments

    name = "get_course_table"
    try:
        args = course_arguments(question, today=campus_today())
        check_cancelled()
    except NeedsUser as error:
        return name, _no_dispatch("needs_user", "clarification", str(error)), False
    except InvalidParameters:
        return name, _no_dispatch("error", "invalid_args",
                                  "课表查询条件无效，本轮未请求教务系统。"), False
    return name, execute(name, args), True
