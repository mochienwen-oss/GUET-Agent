# db.py —— SQLAlchemy 引擎、ORM 模型、建表与种子管理员
from datetime import datetime

from sqlalchemy import (
    JSON, Boolean, Column, Date, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint, create_engine,
)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

from core.config import settings
from security.passwords import hash_password

_DB_URL = settings.database_url
if not _DB_URL:
    raise RuntimeError(
        "DATABASE_URL 未配置：主库为 PostgreSQL(pgvector)，请在项目根 .env 设置 "
        "DATABASE_URL=postgresql+psycopg://...（旧 MySQL 静默回退已移除）")
# 连接超时显式收紧：运行记录等旁路写入失败时应快速降级，而不是把请求拖住。
_CONNECT_ARGS = {'connect_timeout': 5} if _DB_URL.startswith('postgresql') else {}
engine = create_engine(_DB_URL, pool_pre_ping=True, pool_recycle=3600,
                       connect_args=_CONNECT_ARGS)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(64), unique=True, nullable=False, index=True)
    password_hash = Column(String(200), nullable=False)
    auth_source = Column(String(16), nullable=False, default='local')
    name = Column(String(64), nullable=False)
    avatar = Column(Text, nullable=True)
    role = Column(String(20), nullable=False, default="user")  # user / admin
    created_at = Column(DateTime, default=datetime.utcnow)


class Session(Base):
    __tablename__ = "sessions"

    token = Column(String(64), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=True)


class EmailNotificationPreference(Base):
    __tablename__ = "email_notification_preferences"
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    enabled = Column(Boolean, default=False, nullable=False)
    mode = Column(String(16), default="scheduled", nullable=False)
    send_time = Column(String(5), default="20:00", nullable=False)
    scheduled_sources = Column(JSON, default=lambda: {"notification": True, "todo": True, "exam": True}, nullable=False)
    template = Column(String(16), default="compact", nullable=False)
    verified_email = Column(String(254))
    pending_email = Column(String(254))
    verification_hash = Column(String(200))
    verification_at = Column(DateTime)
    verification_attempts = Column(Integer, default=0, nullable=False)
    revision = Column(Integer, default=0, nullable=False)
    enabled_at = Column(DateTime)
    next_digest_at = Column(DateTime)
    school_status = Column(JSON)
    source_observed_at = Column(JSON)
    collected_at = Column(DateTime)
    collection_version = Column(Integer, default=0, nullable=False)
    handled_collection = Column(Integer, default=0, nullable=False)
    digest_date = Column(Date)


class EmailNotificationDelivery(Base):
    __tablename__ = "email_notification_deliveries"
    id = Column(String(32), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    preference_revision = Column(Integer, nullable=False)
    scheduled_date = Column(Date)
    details = Column(JSON)
    status = Column(String(16), index=True, nullable=False)
    attempts = Column(Integer, default=0, nullable=False)
    updated_at = Column(DateTime, nullable=False)
    next_attempt_at = Column(DateTime, nullable=False)


class EmailNotificationEvent(Base):
    __tablename__ = "email_notification_events"
    __table_args__ = (UniqueConstraint("user_id", "source", "source_id", "version"),)
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)
    source = Column(String(16), nullable=False)
    source_id = Column(String(160), nullable=False)
    version = Column(String(64), nullable=False)
    payload = Column(JSON, nullable=False)
    observed_at = Column(DateTime, nullable=False)
    expires_at = Column(DateTime)
    active = Column(Boolean, default=True, nullable=False)
    delivery_id = Column(String(32), ForeignKey("email_notification_deliveries.id"), index=True)


class EmailNotificationDailyCheck(Base):
    __tablename__ = "email_notification_daily_checks"
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    local_date = Column(Date, primary_key=True)
    status = Column(String(16), nullable=False)
    updated_at = Column(DateTime, nullable=False)


class Conversation(Base):
    __tablename__ = "conversations"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    title = Column(String(200), default="新对话")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    messages = relationship("Message", back_populates="conversation",
                            cascade="all, delete-orphan")


class Message(Base):
    __tablename__ = "messages"

    id = Column(Integer, primary_key=True, index=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id"),
                             nullable=False, index=True)
    role = Column(String(20), nullable=False)  # user / assistant
    content = Column(Text, nullable=False)
    retrieved_docs = Column(JSON, nullable=True)  # 本次检索引用的文档片段
    answer_json = Column(JSON, nullable=True)  # final-answer/1，旧消息保留null
    # 本条消息关联的会话文件（上传的表格 / 生成的表格结果），存不透明 file_id。
    files = Column(JSON, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    conversation = relationship("Conversation", back_populates="messages")


class MemoryControl(Base):
    __tablename__ = 'memory_control'
    id = Column(Integer, primary_key=True)
    cutoff_message_id = Column(Integer, nullable=False)
    generation = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class MemoryOwner(Base):
    __tablename__ = 'memory_owners'
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    revision = Column(Integer, nullable=False, default=0)
    epoch = Column(Integer, nullable=False, default=0)
    maintenance_due = Column(DateTime, nullable=True)
    maintenance_cursor = Column(String(64), nullable=True)
    maintenance_lease = Column(String(64), nullable=True)
    maintenance_lease_until = Column(DateTime, nullable=True)


class MemoryJob(Base):
    __tablename__ = 'memory_jobs'
    __table_args__ = (UniqueConstraint('assistant_message_id', name='uq_memory_job_assistant'),)
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    conversation_id = Column(Integer, ForeignKey('conversations.id', ondelete='CASCADE'), nullable=False)
    user_message_id = Column(Integer, ForeignKey('messages.id', ondelete='CASCADE'), nullable=False)
    batch_message_ids = Column(JSON, nullable=True)  # None 表示升级前的单轮任务
    batch_cursor = Column(Integer, nullable=False, default=0, server_default='0')
    assistant_message_id = Column(Integer, ForeignKey('messages.id', ondelete='CASCADE'), nullable=False)
    epoch = Column(Integer, nullable=False)
    generation = Column(Integer, nullable=False)
    status = Column(String(16), nullable=False, default='pending', index=True)
    attempts = Column(Integer, nullable=False, default=0)
    lease_token = Column(String(64), nullable=True)
    lease_until = Column(DateTime, nullable=True)
    next_attempt_at = Column(DateTime, nullable=True)
    error_code = Column(String(64), nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class MemoryConversationProgress(Base):
    __tablename__ = 'memory_conversation_progress'
    conversation_id = Column(Integer, ForeignKey('conversations.id', ondelete='CASCADE'), primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    epoch = Column(Integer, nullable=False)
    generation = Column(Integer, nullable=False)
    pending_message_ids = Column(JSON, nullable=False, default=list)
    processed_assistant_id = Column(Integer, nullable=False, default=0)


class ChatFile(Base):
    """会话内文件：用户上传的表格，或工具生成的表格结果。

    只存元数据；实体文件落在 `data/chat_files/<conversation_id>/` 下，
    所有读取/下载都必须经 `documents.chat_files` 校验归属，禁止拿路径直接当下载地址。
    """

    __tablename__ = "chat_files"

    id = Column(String(32), primary_key=True)
    # 删除会话时让数据库连带删除文件记录：否则外键会挡住会话删除（实测踩过）。
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="CASCADE"),
                             nullable=False, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    role = Column(String(16), nullable=False)  # upload / result
    filename = Column(String(255), nullable=False)
    path = Column(String(512), nullable=False)
    size = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)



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


class AgentRun(Base):
    """一轮 Agent 运行的身份与用量。只记录必要字段，不存提示词正文或凭据。"""
    __tablename__ = "agent_runs"

    run_id = Column(String(32), primary_key=True)
    user_id = Column(Integer, nullable=True, index=True)
    conversation_id = Column(Integer, nullable=True, index=True)
    task = Column(String(32), nullable=False)
    purpose = Column(String(32), nullable=False)
    status = Column(String(16), nullable=False, default="running", index=True)
    stop_reason = Column(String(32), nullable=True)
    error_code = Column(String(64), nullable=True)
    profile = Column(String(32), nullable=True)
    model = Column(String(128), nullable=True)
    input_tokens = Column(Integer, nullable=True)
    cached_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    reasoning_tokens = Column(Integer, nullable=True)
    usage_status = Column(String(16), nullable=False, default="unknown")
    meta = Column(JSON, nullable=True)
    started_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)
    finished_at = Column(DateTime, nullable=True)
    latency_ms = Column(Integer, nullable=True)


class AgentCall(Base):
    """一次模型或工具调用；用量未知时保留 NULL，不写 0。"""
    __tablename__ = "agent_calls"

    id = Column(Integer, primary_key=True)
    run_id = Column(String(32), ForeignKey("agent_runs.run_id", ondelete="CASCADE"),
                    nullable=False, index=True)
    seq = Column(Integer, nullable=False, default=0)
    kind = Column(String(16), nullable=False)  # llm / tool
    name = Column(String(64), nullable=False)
    purpose = Column(String(32), nullable=True)
    attempt = Column(Integer, nullable=False, default=1)
    status = Column(String(16), nullable=False, default="success")
    error_code = Column(String(64), nullable=True)
    input_tokens = Column(Integer, nullable=True)
    cached_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    reasoning_tokens = Column(Integer, nullable=True)
    usage_status = Column(String(16), nullable=False, default="unknown")
    latency_ms = Column(Integer, nullable=True)
    meta = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow, index=True)


class AgentBudgetDay(Base):
    __tablename__ = 'agent_budget_days'
    user_id = Column(Integer, primary_key=True)
    day = Column(String(10), primary_key=True)
    used = Column(Integer, nullable=False, default=0)
    reserved = Column(Integer, nullable=False, default=0)


class AgentBudgetReservation(Base):
    __tablename__ = 'agent_budget_reservations'
    id = Column(String(32), primary_key=True)
    user_id = Column(Integer, nullable=False)
    day = Column(String(10), nullable=False)
    amount = Column(Integer, nullable=False)
    status = Column(String(16), nullable=False, default='reserved')
    #: 预留所属运行；崩溃后可按运行核对是否真的发过请求。
    run_id = Column(String(32), nullable=True, index=True)
    #: 预留租约；进程崩溃不会永久占用当日额度。
    expires_at = Column(DateTime, nullable=True, index=True)


def init_db():
    """建表（已存在则跳过），并做轻量补列迁移。"""
    Base.metadata.create_all(bind=engine)
    _migrate_users()
    _migrate_sessions()
    _migrate_email_deliveries()
    _migrate_documents()
    _migrate_messages()
    _migrate_memory_jobs()
    _migrate_chat_files()
    _migrate_budget()
    _migrate_document_versions()


def _migrate_sessions() -> None:
    from sqlalchemy import inspect
    with engine.begin() as conn:
        if "expires_at" not in {row["name"] for row in inspect(conn).get_columns("sessions")}:
            conn.exec_driver_sql("ALTER TABLE sessions ADD COLUMN expires_at TIMESTAMP NULL")


def _migrate_email_deliveries() -> None:
    from sqlalchemy import inspect
    table = EmailNotificationDelivery.__tablename__
    with engine.begin() as conn:
        if "details" in {row["name"] for row in inspect(conn).get_columns(table)}:
            return
        conn.exec_driver_sql("ALTER TABLE email_notification_deliveries ADD COLUMN details JSON NULL")
        # Model mode previously ignored these flags. Keep it active for any
        # existing subscriber whose saved scheduled-mode flags were all off.
        prefs = EmailNotificationPreference.__table__
        active_model = prefs.select().with_only_columns(prefs.c.user_id, prefs.c.scheduled_sources).where(
            prefs.c.enabled.is_(True), prefs.c.mode == "model")
        for user_id, sources in conn.execute(active_model).all():
            if not any((sources or {}).values()):
                conn.execute(prefs.update().where(prefs.c.user_id == user_id).values(
                    scheduled_sources={"notification": True, "todo": True, "exam": True}))


def _migrate_budget() -> None:
    """预留账本补列：旧表没有租约时，崩溃会永久占用当日额度。"""
    from sqlalchemy import inspect
    with engine.begin() as conn:
        columns = {row['name'] for row in inspect(conn).get_columns('agent_budget_reservations')}
        if 'run_id' not in columns:
            conn.exec_driver_sql('ALTER TABLE agent_budget_reservations ADD COLUMN run_id VARCHAR(32) NULL')
        if 'expires_at' not in columns:
            conn.exec_driver_sql('ALTER TABLE agent_budget_reservations ADD COLUMN expires_at TIMESTAMP NULL')


def _migrate_document_versions() -> None:
    from sqlalchemy import inspect
    with engine.begin() as conn:
        document_columns = {row['name'] for row in inspect(conn).get_columns('document_versions')}
        if 'parse_issues' not in document_columns:
            conn.exec_driver_sql('ALTER TABLE document_versions ADD COLUMN parse_issues JSON NULL')


def _migrate_memory_jobs() -> None:
    from sqlalchemy import inspect
    with engine.begin() as conn:
        columns = {row['name'] for row in inspect(conn).get_columns('memory_jobs')}
        if 'batch_message_ids' not in columns:
            conn.exec_driver_sql('ALTER TABLE memory_jobs ADD COLUMN batch_message_ids JSON NULL')
        if 'batch_cursor' not in columns:
            conn.exec_driver_sql('ALTER TABLE memory_jobs ADD COLUMN batch_cursor INTEGER NOT NULL DEFAULT 0')


def _migrate_users() -> None:
    from sqlalchemy import inspect
    with engine.begin() as conn:
        columns = {row['name'] for row in inspect(conn).get_columns('users')}
        if 'avatar' not in columns:
            conn.exec_driver_sql('ALTER TABLE users ADD COLUMN avatar TEXT NULL')
        if 'auth_source' not in columns:
            conn.exec_driver_sql("ALTER TABLE users ADD COLUMN auth_source VARCHAR(16) NOT NULL DEFAULT 'local'")


def _migrate_chat_files() -> None:
    """确保 chat_files 外键是 ON DELETE CASCADE。

    `create_all` 不会改动已存在的约束，而早期版本按默认 RESTRICT 建的，
    结果删除会话会被外键挡住（会话删不掉）。这里只重建这一条约束，数据不动。
    """
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "ALTER TABLE chat_files DROP CONSTRAINT IF EXISTS chat_files_conversation_id_fkey")
            conn.exec_driver_sql(
                "ALTER TABLE chat_files ADD CONSTRAINT chat_files_conversation_id_fkey "
                "FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE")
    except Exception:  # 迁移失败不应挡住启动；删除会话时会给出明确报错
        pass


def _migrate_messages() -> None:
    from sqlalchemy import inspect
    with engine.begin() as conn:
        columns = {row["name"] for row in inspect(conn).get_columns("messages")}
        if "answer_json" not in columns:
            conn.exec_driver_sql("ALTER TABLE messages ADD COLUMN answer_json JSON NULL")
        if "files" not in columns:
            conn.exec_driver_sql("ALTER TABLE messages ADD COLUMN files JSON NULL")


def _migrate_documents() -> None:
    """为已有 documents 表补列（create_all 不会改动已存在表的结构）。"""
    from sqlalchemy import inspect
    with engine.begin() as conn:
        columns = {row['name'] for row in inspect(conn).get_columns('documents')}
        for name, ddl in (('content', 'TEXT'), ('source_metadata', 'JSON'),
                          ('category', "VARCHAR(100) NOT NULL DEFAULT ''")):
            if name not in columns:
                conn.exec_driver_sql(f'ALTER TABLE documents ADD COLUMN {name} {ddl}')


def seed_admin():
    """首次启动创建管理员种子账号。"""
    db = SessionLocal()
    try:
        exists = db.query(User).filter(User.username == settings.admin_username).first()
        if not exists:
            if not settings.admin_password:
                raise RuntimeError(
                    "ADMIN_PASSWORD 未配置：拒绝用空口令创建管理员账号。"
                    "请在 .env 设置 ADMIN_PASSWORD 后重启。")
            db.add(User(
                username=settings.admin_username,
                password_hash=hash_password(settings.admin_password),
                name="系统管理员",
                role="admin",
            ))
            db.commit()
    finally:
        db.close()


def get_db():
    """FastAPI 依赖：每请求一个会话。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# 培养方案业务层模型（backend/database/curriculum_models.py）已获授权接入正式库：
# 2026-11-10/11 培养方案全量入库与审核台上线时批准建表（7 张），由
# routers/admin_review.py 导入并经 init_db 的 create_all 维护。
# 历史：Phase 1 曾按方案 §13.2 仅在隔离库显式导入，该限制已随正式接入解除。
