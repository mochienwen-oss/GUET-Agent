"""Authorize, validate and invoke one tool without knowing its business domain."""
import json

from pydantic import ValidationError

from agent.core.request_control import check_cancelled, tool_deadline
from .definition import ToolSpec
from . import policy


class ToolExecutionError(RuntimeError):
    """A known capability failure with a public error code and safe detail."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code


def execute(spec: ToolSpec, arguments: dict, *, runtime_context=None, scoped_invoke=None):
    check_cancelled()
    decision = policy.authorize_tool(spec, arguments or {}, runtime_context)
    if not decision.allowed:
        return {"status": "error", "error": {"code": decision.code, "detail": decision.reason}}
    try:
        if scoped_invoke is None:
            if spec.handler is None:
                return {"status": "error", "error": {"code": "unknown_tool", "detail": "未绑定可执行的业务接口"}}
            clean = spec.args_schema.model_validate(arguments).model_dump()
        else:
            # Provider arguments are JSON: valid ISO dates survive strict type checks,
            # while invented fields and numeric/boolean coercions do not.
            clean = spec.args_schema.model_validate_json(
                json.dumps(arguments, ensure_ascii=False, allow_nan=False), strict=True, extra="forbid"
            ).model_dump(mode="json")
    except ValidationError as error:
        detail = "; ".join("%s: %s" % (".".join(map(str, row["loc"])), row["msg"])
                           for row in error.errors()[:3])
        return {"status": "error", "error": {"code": "invalid_args", "detail": detail}}
    except (TypeError, ValueError):
        return {"status": "error", "error": {"code": "invalid_args", "detail": "参数不是有效的 JSON"}}
    try:
        with tool_deadline(spec.timeout_seconds):
            if scoped_invoke is not None:
                result = scoped_invoke(spec.name, clean)
            elif spec.needs_context:
                if runtime_context is None:
                    raise ValueError('工具缺少已验证的运行上下文')
                result = spec.handler(runtime_context=runtime_context, **clean)
            else:
                result = spec.handler(**clean)
        check_cancelled()
        return result
    except TimeoutError:
        # Outside tool_deadline: an expired whole turn or explicit cancellation
        # still propagates. A local timeout is a real observation, not "no data".
        check_cancelled()
        return {"status": "error", "error": {"code": "tool_timeout",
                "detail": "工具未在时限内返回，不能据此判断是否有数据或写入是否完成。"}}
    except InterruptedError:
        raise
    except ValueError as error:
        # Expected input and workspace errors tell the model how to recover.
        return {"status": "error", "error": {"code": "invalid_args", "detail": str(error)[:300]}}
    except ToolExecutionError as error:
        return {"status": "error", "error": {"code": error.code, "detail": str(error)}}
    except Exception:
        return {"status": "error", "error": {"code": "tool_failed", "detail": '工具未能完成，请检查输入或稍后重试'}}
