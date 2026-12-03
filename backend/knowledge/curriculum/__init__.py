# knowledge.curriculum —— 培养方案结构化投影（Phase 1）
#
# 只做「既有表格结构 → 培养方案业务事实」的投影与校验，不重新解析、不改检索。
from knowledge.curriculum.extract import extract
from knowledge.curriculum.publish import publish_curriculum
from knowledge.curriculum.validate import validate

__all__ = ["extract", "publish_curriculum", "validate"]
