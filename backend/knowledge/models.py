from datetime import datetime

from sqlalchemy import JSON, Boolean, Column, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint

from database.base import Base


class IngestDraft(Base):
    """入库草稿：程序只解析到这里，人工在复核台确认后才写正式表。

    ★ 这是「程序只负责解析提取、不得自动入库」的落地载体：
      parse（写草稿）与 publish（写 documents/knowledge_chunks/curriculum_*）
      是两个独立动作，中间必须有人工确认。
    """

    __tablename__ = "ingest_drafts"

    id = Column(Integer, primary_key=True, index=True)
    filename = Column(String(300), nullable=False)
    title = Column(String(200), nullable=False, index=True)
    doc_type = Column(String(20), nullable=False)      # 培养方案 / 规章制度
    status = Column(String(20), nullable=False, default="draft")  # draft/published/rejected
    source_path = Column(Text, nullable=True)
    pages = Column(Integer, default=0)
    chunk_count = Column(Integer, default=0)
    max_paragraph_chars = Column(Integer, default=0)    # 人工调整的段落块上限，0=不限
    warnings = Column(JSON, nullable=True)              # 质量门/解析告警
    parse_issues = Column(JSON, nullable=True)
    markdown = Column(Text, nullable=True)
    chunks = Column(JSON, nullable=True)                # 人工确认后的切块（发布时原样入向量库）
    curriculum = Column(JSON, nullable=True)            # 培养方案抽取产物（待审）
    note = Column(Text, nullable=True)
    reviewed_by = Column(String(100), nullable=True)
    reviewed_at = Column(DateTime, nullable=True)
    published_document_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


class Document(Base):
    __tablename__ = "documents"
    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(200), nullable=False)
    source_type = Column(String(50), default="txt")
    chunk_count = Column(Integer, default=0)
    status = Column(String(20), default="ready")  # ready / processing / failed
    category = Column(String(100), default="")  # 分类 / 文件夹
    content = Column(Text, nullable=True)  # 全文原文
    source_metadata = Column(JSON, nullable=True)  # 引用展示信息，不参与检索或向量计算
    uploaded_at = Column(DateTime, default=datetime.utcnow)


class DocumentVersion(Base):
    """文档版本身份（规格 2.1）：正文/表/图/课程事实/引用都归属 document_id + version_id。

    version_id 取内容 sha256 —— 与引用回看既有的 source_sha256 一致性检查同源，
    旧引用天然定位不到新版本。文件路径不是身份，也不出现在任何对外契约里。
    """
    __tablename__ = "document_versions"

    id = Column(Integer, primary_key=True, index=True)
    document_id = Column(Integer, ForeignKey("documents.id", ondelete="CASCADE"),
                         nullable=False, index=True)
    version_id = Column(String(64), nullable=False, index=True)
    title = Column(String(200), nullable=False)
    document_type = Column(String(50), nullable=True)
    scope = Column(JSON, nullable=True)          # 仅有依据时填（major/cohort/...）
    source_available = Column(Boolean(), nullable=False, default=False)
    status = Column(String(16), nullable=False, default="processing")
    # ★ 解析期页级问题（阶段一问题 2）：OCR 失败页/未识别页/版面降级绑定到
    #   **最终版本**，保存后查询仍可表达 —— 不是上传时的一次性提示。
    #   {"failed_pages": [...], "empty_pages": [...], "layout_degraded": bool}
    parse_issues = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    __table_args__ = (UniqueConstraint("document_id", "version_id",
                                       name="uq_document_version"),)


class DocumentAsset(Base):
    """原始文件实体（如解析前的 PDF）的服务器内部登记。

    asset_id 是服务器生成的不透明标识；storage_key 只属于内部存储实现，
    **禁止**进入工具契约、Schema、模型上下文或返回来源。候选期 document_id 为空，
    保存（入库）时绑定到最终文档版本。
    """
    __tablename__ = "document_assets"

    asset_id = Column(String(32), primary_key=True)
    document_id = Column(Integer, nullable=True, index=True)
    version_id = Column(String(64), nullable=True, index=True)
    filename = Column(String(255), nullable=False)
    content_type = Column(String(100), nullable=True)
    size = Column(Integer, nullable=False, default=0)
    storage_key = Column(String(512), nullable=False)      # 内部实现，不对外
    source_content_sha256 = Column(String(64), nullable=True)  # 解析出的 markdown 内容指纹
    created_at = Column(DateTime, default=datetime.utcnow)


class FactCell(Base):
    """类型化事实单元（P4）：数值/条件不经模型记忆，答案与校验只信 SQL。

    首期投影 curriculum（课程学分/学时、模块要求、统计），证据锚点指向
    table_id/row_id；verification_status 与人审闸门同源。
    """
    __tablename__ = "fact_cells"

    id = Column(Integer, primary_key=True)
    plan_id = Column(Integer, ForeignKey("curriculum_plans.id", ondelete="CASCADE"),
                     nullable=False, index=True)
    fact_type = Column(String(32), nullable=False)   # course_credit/course_hours/module_requirement/statistic
    subject = Column(String(300), nullable=False)
    value = Column(Numeric(12, 2), nullable=True)
    unit = Column(String(16), nullable=True)         # 学分/学时
    conditions = Column(JSON, nullable=True)
    table_id = Column(String(32), nullable=True)
    row_id = Column(String(32), nullable=True)
    verification_status = Column(String(16), nullable=False, default="pending")
    created_at = Column(DateTime, default=datetime.utcnow)
