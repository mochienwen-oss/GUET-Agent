# Database engine, model registration, and startup migrations.
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from core.config import settings
from database.base import Base
from security.passwords import hash_password

# Domain models are registered here before create_all and remain available to existing callers.
from agent.models import AgentRun, AgentCall
from artifacts.models import ChatFile
from conversations.models import Conversation, Message
from knowledge.models import IngestDraft, Document, DocumentVersion, DocumentAsset, FactCell
from llm.models import AgentBudgetDay, AgentBudgetReservation
from memory.models import MemoryControl, MemoryOwner, MemoryJob, MemoryConversationProgress
from notifications.models import (
    EmailNotificationPreference,
    EmailNotificationDelivery,
    EmailNotificationEvent,
    EmailNotificationDailyCheck,
)
from security.models import User, Session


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
