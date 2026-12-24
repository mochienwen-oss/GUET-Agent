"""Registered tool contracts; each request supplies only its own authorized service bindings."""
from dataclasses import replace
from functools import partial

from pydantic import BaseModel, Field

from agent.runtime.tools.definition import ToolSpec
from agent.runtime.tools.execution import execute
from agent.runtime.tools import results as tool_results
from .examples import ReadScenarioExamplesArgs, _read_scenario_examples
from .regulations import _search

from campus.schemas import CampusArgs, CampusContinueArgs, CourseTableArgs
from campus.tool import (DESCRIPTION as CAMPUS_DESCRIPTION, start_campus_service,
                                     continue_campus_service, get_course_table)
from artifacts.document import Document, create_document
from artifacts.sheets.schemas import TableCompute, TableDescribe
from campus.schemas import Change, FreeClassroomRequest, MemoryKey, Sources
from knowledge.retrieval.schemas import SearchRegulationsArgs
from knowledge.retrieval.tool import DESCRIPTION
from artifacts.sheets.tool import COMPUTE as SHEET_COMPUTE, DESCRIBE as SHEET_DESCRIBE
from artifacts.sheets.tool import compute_table, describe_table
from memory.user_memory import list_memories, forget_memories
from notifications.campus import CampusAlertArgs, read_campus_alerts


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


# FastAPI query parameters in campus_parity.notifications/bulletins, not extra planning fields.
class NotificationListArgs(BaseModel):
    limit: int = Field(default=20, ge=1, le=50)


class BulletinPageArgs(BaseModel):
    page: int = Field(default=1, ge=1, le=99999)
    page_size: int = Field(default=20, ge=1, le=50)


def _bound(name, description, arguments, effect='read_private'):
    # Only executable when the signed application binds a handler for this request.
    return ToolSpec(name, description, arguments, None, effect=effect)


REGISTRY = {
    'free_classrooms': _bound('free_classrooms', '按学校原条件查空教室，返回楼栋与教室明细；不预约。', FreeClassroomRequest),
    'exams': _bound('exams', '查看本人本学期课表中标注的临近考试，返回课程和可用的具体日期。', CampusAlertArgs),
    'read_notifications': _bound('read_notifications', '查看本人教学平台的通知。', NotificationListArgs),
    'read_bulletins': _bound('read_bulletins', '分页查看本人教学平台的公告。', BulletinPageArgs),
    'read_todos': _bound('read_todos', '查看本人教学平台的待办事项。', CampusAlertArgs),
    'email_status': _bound('email_status', '查看本人邮件设置和投递可用性，不显示凭据。', CampusAlertArgs),
    'email_preview': _bound('email_preview', '从所选真实来源生成邮件预览；不发送，发送在邮件界面确认。', Sources),
    'read_campus_preferences': _bound('read_campus_preferences', '查看本人保存的校园偏好，不代表账户授权。', CampusAlertArgs),
    'set_campus_preference': _bound('set_campus_preference', '用户明确要求保存时设置一项校园偏好。', Change, 'change_private'),
    'forget_campus_preference': _bound('forget_campus_preference', '用户明确要求忘记时删除指定校园偏好。', MemoryKey, 'change_private'),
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
    'create_document': ToolSpec('create_document', '用户明确要求生成 Word 或 Markdown 文件时，将完整内容保存为会话文件。', Document, create_document, needs_context=True, effect='create_artifact', timeout_seconds=30),
    'continue_campus_service': ToolSpec('continue_campus_service', '用户回答校园任务的补问或要求继续当前校园任务时使用，保留原有页面和条件。', CampusContinueArgs, continue_campus_service, needs_context=True, effect='read_private', timeout_seconds=60),
    "search_regulations": ToolSpec(
        "search_regulations", DESCRIPTION, SearchRegulationsArgs, _search,
        effect='read_public', timeout_seconds=60),
    "describe_table": ToolSpec(
        "describe_table", SHEET_DESCRIBE, TableDescribe, describe_table, needs_context=True,
        effect='read_private', timeout_seconds=30),
    "compute_table": ToolSpec(
        "compute_table", SHEET_COMPUTE, TableCompute, compute_table, needs_context=True,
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


# A visibility subset, not a second tool registry. Historical non-campus workflows
# can never be selected just because an older implementation remains importable.
CAMPUS_TOOL_NAMES = frozenset(
    n for n, spec in REGISTRY.items() if spec.handler is None
) | {'get_course_table', 'read_campus_alerts', 'search_regulations',
     'create_document', 'describe_table', 'compute_table',
     'list_memories', 'forget_memories', 'read_tool_result'}


def campus_schemas(names):
    schemas = []
    for name in dict.fromkeys(names):
        if name in CAMPUS_TOOL_NAMES:
            definition = REGISTRY[name].schema()
            # Runtime rejects unregistered fields; accurately describe optional
            # fields rather than claiming provider strict decoding is supported.
            definition['function']['parameters']['additionalProperties'] = False
            schemas.append(definition)
    return schemas


def call_scoped(name, args, *, available, runtime_context, invoke):
    """Dispatch only through this request's adapter (never a legacy fallback)."""
    if name not in CAMPUS_TOOL_NAMES or name not in available or not callable(invoke):
        return {'status':'error', 'error':{'code':'unknown_tool','detail':'未开放此工具'}}
    return execute(REGISTRY[name], args, runtime_context=runtime_context, scoped_invoke=invoke)


CLASSROOM_SERVER_TOOLS = frozenset({"start_campus_service", "continue_campus_service"})


def schema_for_model(name):
    """Build one definition, only for a registered model-visible tool."""
    if name in CLASSROOM_SERVER_TOOLS:
        return None
    spec = REGISTRY.get(name)
    return spec.schema() if spec is not None and spec.handler is not None else None


def call(name, args=None, *, runtime_context=None, source_question=None):
    spec = REGISTRY.get(name)
    if spec is None:
        return {"status": "error", "error": {"code": "unknown_tool", "detail": "未开放此工具"}}
    if name == 'search_regulations' and source_question is not None:
        # Bind server-supplied user context after selecting the tool, outside its model schema.
        spec = replace(spec, handler=partial(spec.handler, source_question=source_question))
    return execute(spec, args or {}, runtime_context=runtime_context)
