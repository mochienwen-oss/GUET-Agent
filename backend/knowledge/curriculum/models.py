# curriculum_models.py —— 培养方案业务层（方案 §4 的最小可行 Schema）
#
# 职责边界：
#   * 本模块**不重新做表格解析**。表格结构、表头语义键、分组父子、行、备注、
#     核验状态、span 来源都在既有层（logical_tables / table_groups / table_rows /
#     table_notes / content_nodes），这里只做「培养方案业务投影」：
#     培养方案身份、类型化课程事实、开课学期、模块要求、官方统计、规则原文。
#   * 每一行业务数据都必须能回到 (document_id, version_id, table_id, row_id, page)。
#
# 与方案 §4 的差异（有意为之，均为"不伪造数据"服务）：
#   1. `plan_courses.module_id` 允许 NULL：跨页模块未能确认时，课程仍然保留，
#      以 review_status='pending' + raw_cells 标注，而不是编一个模块名或丢行。
#   2. `category_path` 用 JSON 而非 TEXT[]：与项目既有 JSON 列一致（SQLite 测试
#      与 PG 生产同构），语义等价。
#   3. `plan_version` 取内容哈希 version_id（内容即版本），唯一键同时含
#      document_id，避免不同文档同专业同年级互相覆盖。
from sqlalchemy import (
    JSON, Boolean, Column, DateTime, ForeignKey, Index, Integer, Numeric,
    SmallInteger, String, Text, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB

#: PG 用 JSONB（GIN 可索引），SQLite 测试退回 JSON——同一模型双库同构
JSONX = JSONB().with_variant(JSON(), "sqlite")

from database.base import Base


class CurriculumPlan(Base):
    """培养方案身份（方案 §4.3）：专业 / 入学年级 / 层次 / 版本。

    身份必须可追溯到具体文档版本：同一专业不同年级、同一文档不同版本都是不同
    的 plan，查询不得跨 plan 混用。
    """

    __tablename__ = "curriculum_plans"

    id = Column(Integer, primary_key=True, autoincrement=True)
    document_id = Column(Integer, nullable=False, index=True)
    version_id = Column(String(64), nullable=False, index=True)
    major_name = Column(String(200), nullable=False)
    admission_year = Column(Integer, nullable=False)
    education_level = Column(String(50), nullable=False, default="unknown")
    plan_version = Column(String(64), nullable=False)
    #: 身份提取的证据（标题原文 / 封面行原文 / 两者是否一致）
    identity_evidence = Column(JSONX, nullable=False, default=dict)
    source_page = Column(Integer, nullable=True)
    review_status = Column(String(16), nullable=False, default="pending")
    created_at = Column(DateTime)

    __table_args__ = (
        UniqueConstraint("document_id", "version_id", name="uq_curriculum_plan_version"),
        Index("idx_curriculum_plan_identity", "major_name", "admission_year",
              "education_level"),
    )


class CurriculumModule(Base):
    """课程模块（方案 §4.4）：父子层级 + 真实合并单元格范围。

    `inheritance`：
      cell                  —— 模块名来自本行的合并单元格
      inherited_across_page —— 片段续页且首行模块格为空，按已确认的续表继承
      unresolved            —— 无法确认（保留行，但模块归属留空/待核）
    """

    __tablename__ = "curriculum_modules"

    id = Column(Integer, primary_key=True, autoincrement=True)
    plan_id = Column(Integer, ForeignKey("curriculum_plans.id", ondelete="CASCADE"),
                     nullable=False, index=True)
    parent_id = Column(Integer, ForeignKey("curriculum_modules.id", ondelete="CASCADE"),
                       nullable=True, index=True)
    name = Column(String(300), nullable=False)
    #: 模块路径（标签列表），用于跨片段合并同一模块与快速比对
    path = Column(JSONX, nullable=False, default=list)
    sort_order = Column(Integer, nullable=True)
    table_id = Column(String(64), nullable=True, index=True)
    row_start = Column(Integer, nullable=True)
    row_end = Column(Integer, nullable=True)
    source_page = Column(Integer, nullable=True)
    inheritance = Column(String(32), nullable=False, default="cell")
    evidence = Column(JSONX, nullable=False, default=dict)
    review_status = Column(String(16), nullable=False, default="pending")


class PlanCourse(Base):
    """课程明细（方案 §4.5）：一个 (plan, 行) 一条记录。

    ★ 课程性质(course_nature) 与 是否必修(is_required) 独立保存：
      实测 000014 大学英语4 就是「性质=必修 / 是否必修=选修」，互相推导会错。
    ★ 学分用 NUMERIC：0.25 / 0.5 不能用二进制浮点。
    ★ credits_state 区分「明确为 0 / 原表留空 / 解析失败 / 不适用」。
    """

    __tablename__ = "plan_courses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    plan_id = Column(Integer, ForeignKey("curriculum_plans.id", ondelete="CASCADE"),
                     nullable=False, index=True)
    module_id = Column(Integer, ForeignKey("curriculum_modules.id", ondelete="SET NULL"),
                       nullable=True, index=True)

    course_code = Column(String(32), nullable=False, index=True)
    course_name = Column(String(300), nullable=False, default="")
    course_category = Column(String(200), nullable=True)
    course_nature = Column(String(100), nullable=True)

    required_raw = Column(String(100), nullable=True)
    is_required = Column(Boolean, nullable=True)

    credits = Column(Numeric(7, 2), nullable=True)
    #: specified / blank / unparsed / not_applicable
    credits_state = Column(String(16), nullable=False, default="blank")

    total_hours = Column(Numeric(8, 2), nullable=True)
    theory_hours = Column(Numeric(8, 2), nullable=True)
    experiment_hours = Column(Numeric(8, 2), nullable=True)
    practice_hours = Column(Numeric(8, 2), nullable=True)

    semester_raw = Column(String(100), nullable=True)
    offering_department = Column(String(200), nullable=True)

    #: 来源锚点（与既有结构化层同一套 ID，不复制来源系统）
    table_id = Column(String(64), nullable=True, index=True)
    row_id = Column(String(64), nullable=True, index=True)
    source_page = Column(Integer, nullable=True)
    raw_cells = Column(JSONX, nullable=False, default=dict)

    review_status = Column(String(16), nullable=False, default="pending")
    #: 结论依据：explicit_group / module_cell / category_match /
    #: continued_merged_cell / none —— 让人能判断"verified"凭什么成立
    verification_source = Column(String(32), nullable=False, default="none")
    #: 待审核的具体原因（pending 必填；verified 也可写依据摘要）
    review_reason = Column(Text, nullable=True)
    #: 解析/归属层面的问题（"模块归属未确认" 等），不隐藏
    issues = Column(JSONX, nullable=False, default=list)

    __table_args__ = (
        Index("idx_plan_course_code", "plan_id", "course_code"),
        Index("idx_plan_course_module", "plan_id", "module_id"),
    )


class CourseTerm(Base):
    """开课学期标准化（方案 §4.6）：原文保留，标准化另存。

    `3、4` → 两条 regular；`暑期` → summer；无法确定 → unknown（不猜）。
    """

    __tablename__ = "course_terms"

    id = Column(Integer, primary_key=True, autoincrement=True)
    plan_course_id = Column(Integer,
                            ForeignKey("plan_courses.id", ondelete="CASCADE"),
                            nullable=False, index=True)
    term_number = Column(SmallInteger, nullable=True)
    term_type = Column(String(16), nullable=False, default="unknown")
    duration_weeks = Column(Numeric(6, 2), nullable=True)
    raw_text = Column(Text, nullable=False)



class CurriculumStatistic(Base):
    """官方学时/学分统计（方案 §4.9）：保存原表数字，不自行求和。"""

    __tablename__ = "curriculum_statistics"

    id = Column(Integer, primary_key=True, autoincrement=True)
    plan_id = Column(Integer, ForeignKey("curriculum_plans.id", ondelete="CASCADE"),
                     nullable=False, index=True)
    category_path = Column(JSONX, nullable=False, default=list)
    course_nature = Column(String(100), nullable=True)

    reported_hours = Column(Numeric(12, 2), nullable=True)
    hours_percentage = Column(Numeric(8, 4), nullable=True)
    reported_credits = Column(Numeric(12, 2), nullable=True)
    credits_percentage = Column(Numeric(8, 4), nullable=True)

    table_id = Column(String(64), nullable=True)
    row_id = Column(String(64), nullable=True)
    source_page = Column(Integer, nullable=True)
    review_status = Column(String(16), nullable=False, default="pending")


class CurriculumRule(Base):
    """培养方案规则原文（方案 §4.8）：Phase 1 只存原文与来源，不做自动认定。

    涉及外部政策文件时只保存引用关系（quoted title），不猜测其内容。
    """

    __tablename__ = "curriculum_rules"

    id = Column(Integer, primary_key=True, autoincrement=True)
    #: 规则身份 = 来源锚点（表备注 note_id / 正文块 chunk_id），全局唯一；
    #  pgvector 检索点用它回读 DB 原文
    rule_id = Column(String(64), nullable=False, unique=True)
    plan_id = Column(Integer, ForeignKey("curriculum_plans.id", ondelete="CASCADE"),
                     nullable=False, index=True)
    module_id = Column(Integer, ForeignKey("curriculum_modules.id", ondelete="SET NULL"),
                       nullable=True, index=True)

    rule_type = Column(String(64), nullable=False)
    title = Column(String(300), nullable=False, default="")
    raw_text = Column(Text, nullable=False)
    structured_rule = Column(JSONX, nullable=True)
    referenced_policy = Column(String(300), nullable=True)

    document_id = Column(Integer, nullable=False)
    version_id = Column(String(64), nullable=False)
    table_id = Column(String(64), nullable=True)
    note_id = Column(String(64), nullable=True)
    source_page = Column(Integer, nullable=True)
    review_status = Column(String(16), nullable=False, default="pending")
