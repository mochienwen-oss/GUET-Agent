# schemas.py —— query_curriculum 参数契约（方案 §7.3）
#
# 字段设计要求逐条落实：
#   * operation 必须来自枚举；
#   * filters 仅允许白名单字段（service 层再校验一次）；
#   * limit 有上限；
#   * 不允许自由 SQL / 任意字段（extra="forbid"）；
#   * 非必要参数全部可省略。
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class QueryCurriculumArgs(BaseModel):
    """query_curriculum 的入参。

    major / admission_year 只是**线索**：工具内部解析并校验出 plan，
    模型不应该也不能直接指定任意 SQL 或未列字段。
    """

    model_config = ConfigDict(extra="forbid")

    operation: Literal["course_lookup", "course_filter", "plan_summary"]
    #: 培养方案线索（由程序解析成 plan；缺失时返回 needs_scope）
    major: str | None = None
    admission_year: int | None = Field(default=None, ge=2000, le=2100)
    #: 已知确切 plan 时可直接给（会校验存在性）
    plan_id: int | None = None

    # ---- course_lookup ----
    course_code: str | None = None
    course_name: str | None = None

    # ---- course_filter（白名单字段，见 service.ALLOWED_FILTERS）----
    filters: dict[str, Any] | None = None

    limit: int = Field(default=30, ge=1, le=200)
