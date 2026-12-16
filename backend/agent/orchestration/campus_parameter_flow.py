"""Guarded classroom conditions in the existing authenticated chat workflow."""
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from agent.core.request_control import check_cancelled
from campus.classroom_parameters import (MESSAGES, local_classroom_decision, parse_classroom,
                                        prepare_classroom)
from campus.parameter_contract import InvalidParameters, NeedsUser, ParameterProtocolError
from llm.llm_api_client import ApiHttpError, ModelResponseError


def campus_today():
    return datetime.now(ZoneInfo("Asia/Shanghai")).date()


def _no_dispatch(status, code, detail):
    return {"status": status, "error": {"code": code, "detail": detail}}


def classroom_step(question, execute, *, previous=None, pending_request=None):
    """No tools on ambiguity; merge the owned previous state only on this server."""
    from application.desktop_full import current
    from campus.tool import _normalize

    today = campus_today()
    name = "continue_campus_service" if previous is not None else "start_campus_service"
    pending = None
    try:
        if pending_request and previous is None:
            prior = local_classroom_decision(pending_request, today=today)
            # Recover explicit preceding filters only when the preceding turn was missing a date.
            if prior.reason == "missing_date":
                pending = prior.query.model_dump(exclude_none=True)
        inherited = previous if previous is not None else pending
        reference = local_classroom_decision(question, today=today, previous=inherited)
        if reference.decision != "ready":
            raise NeedsUser(MESSAGES[reference.reason])
        # A server-local date/filter check runs first; the fixture can never widen the question.
        expected, expected_clear = prepare_classroom(reference, question, today=today, previous=inherited)
        profile = current()
        if profile and profile.classroom_parameters_fixture:
            candidate = parse_classroom(profile.extract_classroom_slots(question, reference, today=today))
        else:
            candidate = reference
        args, clear = prepare_classroom(candidate, question, today=today, previous=inherited)
        if args != expected or set(clear) != set(expected_clear):
            raise InvalidParameters("A stated filter was omitted or changed.")
        normalized = _normalize(args, inherited, clear)
        check_cancelled()
    except NeedsUser as error:
        return name, _no_dispatch("needs_user", "clarification", str(error)), False
    except (ParameterProtocolError, ModelResponseError, ApiHttpError, httpx.HTTPError):
        return name, _no_dispatch("error", "parameter_protocol",
                                  "未能可靠提取查询条件，本轮未查询教务系统。"), False
    except (InvalidParameters, ValueError):
        return name, _no_dispatch("error", "invalid_args",
                                  "查询条件未通过校验，本轮未查询教务系统。请核对日期和筛选条件。"), False

    if previous is not None:
        # Registry binds the server-authenticated RuntimeContext; no provider identity fields.
        return name, execute(name, {"instruction": question, "query": args, "clear": clear}), True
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
