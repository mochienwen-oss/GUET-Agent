from datetime import datetime

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint

from database.base import Base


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
