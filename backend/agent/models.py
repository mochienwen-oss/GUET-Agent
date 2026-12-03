from datetime import datetime

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer, String

from database.base import Base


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
