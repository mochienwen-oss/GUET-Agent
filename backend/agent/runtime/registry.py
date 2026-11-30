"""Tool definitions share one input model with their execution validator."""
from dataclasses import asdict, dataclass
from typing import Callable, Literal

from pydantic import BaseModel, Field, ValidationError

from core.paths import BACKEND_ROOT

from agent.core.request_control import check_cancelled
from agent.runtime import tool_policy, tool_results
from agent.tools.campus.schemas import CampusArgs, CampusContinueArgs, CourseTableArgs
from agent.tools.campus.tool import (DESCRIPTION as CAMPUS_DESCRIPTION, start_campus_service,
                                     continue_campus_service, get_course_table)
from agent.tools.document.tool import DocumentArgs, create_document
from agent.tools.search_regulations.schemas import SearchRegulationsArgs
from agent.tools.search_regulations.tool import DESCRIPTION, search_regulations_result
from agent.tools.sheets.schemas import ComputeArgs, DescribeArgs
from agent.tools.sheets.tool import COMPUTE as SHEET_COMPUTE, DESCRIBE as SHEET_DESCRIBE
from agent.tools.sheets.tool import compute_table, describe_table
from agent.runtime.user_memory import list_memories, forget_memories
from notifications.campus import CampusAlertArgs, read_campus_alerts


ExampleCategory = Literal['conversation', 'regulations', 'classrooms', 'timetable',
                          'spreadsheets', 'documents', 'memory']


class ReadScenarioExamplesArgs(BaseModel):
    categories: list[ExampleCategory] = Field(
        min_length=1,
        description='按当前任务需要选择主题，可一次选择多个；conversation 普通对话，regulations 学校规定与证据，classrooms 空教室，timetable 个人课表，spreadsheets 表格处理，documents 文档生成，memory 记忆查看和遗忘。')


_EXAMPLE_FILES = {
    'conversation': 'conversation.txt',
    'regulations': 'regulations.txt',
    'classrooms': 'classrooms.txt',
    'timetable': 'timetable.txt',
    'spreadsheets': 'spreadsheets.txt',
    'documents': 'documents.txt',
    'memory': 'memory.txt',
}


def _read_scenario_examples(categories):
    """Read only installed, named example files; never accept a user path."""
    directory = BACKEND_ROOT / 'prompts' / 'examples'
    examples = []
    for category in dict.fromkeys(categories):
        filename = _EXAMPLE_FILES[category]
        examples.append({'category': category,
                         'content': (directory / filename).read_text(encoding='utf-8').strip()})
    return {'status': 'success', 'data': {'examples': examples}}


class ListMemoriesArgs(BaseModel):
    offset: int = 0


class ReadToolResultArgs(BaseModel):
    ref: str = Field(min_length=32, max_length=32, pattern=r'^[0-9a-f]{32}$',
                     description='工具结果里的 result_ref')
    offset: int = Field(default=0, ge=0, description='按字符计的起始位置')
    limit: int = Field(default=4000, ge=200, le=8000, description='本次读取的字符数')


class ForgetMemoriesArgs(BaseModel):
    ids: list[str] | None = None
    all_memories: bool = False


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_schema: type[BaseModel]
    handler: Callable
    needs_context: bool = False
    effect: str = 'read_public'
    required_capability: str | None = None
    timeout_seconds: float = 30.0

    def schema(self):
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": self.args_schema.model_json_schema()}}


def _search(*, source_question=None, **arguments):
    from documents.catalog.document_availability import require_ready
    revision = require_ready()
    result = (search_regulations_result(**arguments, source_question=source_question)
              if source_question is not None else search_regulations_result(**arguments))
    require_ready(revision)
    return {"status": result.status, "data": result.data,
            "sources": [asdict(source) for source in result.sources],
            "source_revision": revision,
            **({"error": asdict(result.error)} if result.error else {})}


REGISTRY = {
    'read_scenario_examples': ToolSpec(
        'read_scenario_examples',
        '按需读取已安装的任务流程示例。仅在需要参考做法时使用，可一次选择多个主题；简单任务可直接处理。示例均为虚构演示，不是当前用户的数据或事实。',
        ReadScenarioExamplesArgs, _read_scenario_examples,
        effect='read_public', timeout_seconds=10),
    'get_course_table': ToolSpec('get_course_table', '读取当前登录用户的个人课表，回答课程、周次、时间、教师、校区、教室和课程备注；可按日期范围筛选。默认使用本人最近同步的数据，要求更新时同步学校；学期 ID 只使用返回的 semesters 列表。', CourseTableArgs, get_course_table, needs_context=True, effect='read_private', timeout_seconds=30),
    'read_campus_alerts': ToolSpec(
        'read_campus_alerts', '读取当前登录用户的教学平台通知、未截止待办和本学期课表中的考试安排。按用户本轮询问使用相应类别，遵循返回的数据来源状态。',
        CampusAlertArgs, read_campus_alerts, needs_context=True, effect='read_private', timeout_seconds=60),
    'list_memories': ToolSpec('list_memories', '用户询问或要求修改、忘记长期记忆时查看自己的记忆；不要凭记忆 ID 猜测。', ListMemoriesArgs, list_memories, needs_context=True, effect='read_private', timeout_seconds=15),
    'forget_memories': ToolSpec('forget_memories', '仅用户明确要求忘记时删除指定记忆；仅明确要求清除全部长期记忆时使用 all_memories。', ForgetMemoriesArgs, forget_memories, needs_context=True, effect='change_private', timeout_seconds=30),
    'create_document': ToolSpec('create_document', '用户明确要求生成 Word 或 Markdown 文件时，将完整内容保存为会话文件。', DocumentArgs, create_document, needs_context=True, effect='create_artifact', timeout_seconds=30),
    'continue_campus_service': ToolSpec('continue_campus_service', '用户回答校园任务的补问或要求继续当前校园任务时使用，保留原有页面和条件。', CampusContinueArgs, continue_campus_service, needs_context=True, effect='read_private', timeout_seconds=60),
    "search_regulations": ToolSpec(
        "search_regulations", DESCRIPTION, SearchRegulationsArgs, _search,
        effect='read_public', timeout_seconds=60),
    "describe_table": ToolSpec(
        "describe_table", SHEET_DESCRIBE, DescribeArgs, describe_table, needs_context=True,
        effect='read_private', timeout_seconds=30),
    "compute_table": ToolSpec(
        "compute_table", SHEET_COMPUTE, ComputeArgs, compute_table, needs_context=True,
        effect='create_artifact', timeout_seconds=60),
    "start_campus_service": ToolSpec(
        "start_campus_service", CAMPUS_DESCRIPTION, CampusArgs, start_campus_service,
        needs_context=True, effect='read_private', timeout_seconds=60),
    "read_tool_result": ToolSpec(
        "read_tool_result",
        "读取被截断的工具结果原文；ref 来自结果里的 result_ref。按字符分页，offset 从 0 开始；只读取本会话自己产生的结果。",
        ReadToolResultArgs, tool_results.read, needs_context=True,
        effect='read_private', timeout_seconds=10),
}


def schemas():
    return [spec.schema() for spec in REGISTRY.values()]


def execute(spec: ToolSpec, arguments: dict, *, runtime_context=None, source_question=None):
    check_cancelled()
    decision = tool_policy.authorize_tool(spec, arguments or {}, runtime_context)
    if not decision.allowed:
        return {"status": "error", "error": {"code": decision.code, "detail": decision.reason}}
    try:
        clean = spec.args_schema.model_validate(arguments).model_dump()
    except ValidationError as error:
        detail = "; ".join("%s: %s" % (".".join(map(str, row["loc"])), row["msg"])
                           for row in error.errors()[:3])
        return {"status": "error", "error": {"code": "invalid_args", "detail": detail}}
    try:
        from agent.core.request_control import tool_deadline
        with tool_deadline(spec.timeout_seconds):
            if spec.name == 'search_regulations' and source_question is not None:
                result = spec.handler(**clean, source_question=source_question)
            elif spec.needs_context:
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
    except Exception as error:
        from documents.catalog.document_availability import SourceUnavailable
        code = "source_unavailable" if isinstance(error, SourceUnavailable) else "tool_failed"
        detail = '资料暂时不可用，请稍后重试' if code == 'source_unavailable' else '工具未能完成，请检查输入或稍后重试'
        return {"status": "error", "error": {"code": code, "detail": detail}}


def call(name, args=None, *, runtime_context=None, source_question=None):
    spec = REGISTRY.get(name)
    if spec is None:
        return {"status": "error", "error": {"code": "unknown_tool", "detail": "未开放此工具"}}
    return execute(spec, args or {}, runtime_context=runtime_context, source_question=source_question)
