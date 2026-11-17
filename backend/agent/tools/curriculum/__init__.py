# agent.tools.curriculum —— query_curriculum 工具（方案 §7 / Phase 2）
#
# 定位（§7.1）：只此一个结构化培养方案查询工具；内部执行预定义查询，
# 不允许模型提供任意 SQL；不新增独立 Agent。
#
# 状态语义（§7.5）放在 data["status"]（业务态）：
#   ok / needs_scope / ambiguous / not_found / unverified / invalid_request / error
# ToolResult.status 用既有工具态映射：
#   ok→success, needs_scope/invalid_request→success, ambiguous/unverified→partial_evidence,
#   not_found→no_evidence, error→tool_failed
# —— 绝不把所有异常统一成"没有检索到相关资料"。
from agent.tools.curriculum.schemas import QueryCurriculumArgs  # noqa: F401
from agent.tools.curriculum.service import query_curriculum, run_query_curriculum  # noqa: F401

__all__ = ["CURRICULUM_DESCRIPTION", "QueryCurriculumArgs", "query_curriculum",
           "run_query_curriculum"]

#: 工具描述（§8.2：沿用主 Agent 的工具选择机制，靠描述区分分工；不另建路由）
CURRICULUM_DESCRIPTION = (
    "查询培养方案的结构化事实：按课程代码/名称查课程（学分、学期、模块归属），"
    "按模块/学期/必修等条件筛选课程，查模块学分要求与子模块数量，查培养方案概要。"
    "三种 operation：course_lookup / course_filter / plan_summary。"
    "问题涉及具体课程或模块清单时优先用它；涉及政策解释、修读规则原文时用 search_regulations。"
    "必须尽量给出专业和年级线索（major / admission_year），否则会返回 needs_scope；"
    "不要猜测用户没说的专业或年级。"
    "结果只含已核验（verified）记录：命中未核验数据时状态为 unverified 或带"
    " completeness=incomplete，必须如实转述\"可能不完整\"，不得当作不存在。"
)
