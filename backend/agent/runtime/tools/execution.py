"""Authorize, validate and invoke one tool without knowing its business domain."""
from pydantic import ValidationError

from agent.core.request_control import check_cancelled, tool_deadline
from .definition import ToolSpec
from . import policy


class ToolExecutionError(RuntimeError):
    """A known capability failure with a public error code and safe detail."""

    def __init__(self, code: str, detail: str):
        super().__init__(detail)
        self.code = code


def execute(spec: ToolSpec, arguments: dict, *, runtime_context=None):
    check_cancelled()
    decision = policy.authorize_tool(spec, arguments or {}, runtime_context)
    if not decision.allowed:
        return {"status": "error", "error": {"code": decision.code, "detail": decision.reason}}
    try:
        clean = spec.args_schema.model_validate(arguments).model_dump()
    except ValidationError as error:
        detail = "; ".join("%s: %s" % (".".join(map(str, row["loc"])), row["msg"])
                           for row in error.errors()[:3])
        return {"status": "error", "error": {"code": "invalid_args", "detail": detail}}
    try:
        with tool_deadline(spec.timeout_seconds):
            if spec.needs_context:
                if runtime_context is None:
                    raise ValueError('工具缺少已验证的运行上下文')
                result = spec.handler(runtime_context=runtime_context, **clean)
            else:
                result = spec.handler(**clean)
        check_cancelled()
        return result
    except (InterruptedError, TimeoutError):
        raise
    except ValueError as error:
        # Expected input and workspace errors tell the model how to recover.
        return {"status": "error", "error": {"code": "invalid_args", "detail": str(error)[:300]}}
    except ToolExecutionError as error:
        return {"status": "error", "error": {"code": error.code, "detail": str(error)}}
    except Exception:
        return {"status": "error", "error": {"code": "tool_failed", "detail": '工具未能完成，请检查输入或稍后重试'}}
