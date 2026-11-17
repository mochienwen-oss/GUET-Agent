# readiness.py —— curriculum 数据就绪检查（任务四）
#
# 目标：curriculum 表/数据未就绪时，`query_curriculum` **不出现在模型可见工具里**，
# 直接调用也返回明确的未就绪状态——复用既有注册机制（ToolSpec + schemas 过滤），
# 不引入新的状态机。
#
# 判定（就绪 = 可执行有意义的查询）：
#   1. curriculum_plans 表存在；
#   2. 至少 1 份培养方案。
# 缓存策略：无。每次一个 COUNT 查询（走主键索引，亚毫秒级）；就绪状态随数据变化
# 即时生效，不需要失效通知。
import logging

logger = logging.getLogger(__name__)


def curriculum_ready(session_factory=None) -> bool:
    """数据是否就绪。任何异常（表不存在/连接失败）都按未就绪处理。"""
    try:
        from sqlalchemy import inspect as sa_inspect

        from database.curriculum_models import CurriculumPlan

        if session_factory is None:
            from database.db import SessionLocal
            session_factory = SessionLocal
        engine = None
        try:
            engine = session_factory.kw["bind"]
        except (AttributeError, KeyError, TypeError):
            engine = None
        if engine is not None:
            try:
                if not sa_inspect(engine).has_table("curriculum_plans"):
                    return False
            except Exception:  # noqa: BLE001 —— 检查失败按未就绪
                return False
        session = session_factory()
        try:
            return session.query(CurriculumPlan.id).limit(1).first() is not None
        finally:
            session.close()
    except Exception as exc:  # noqa: BLE001
        logger.debug("curriculum readiness check failed: %s", exc)
        return False
