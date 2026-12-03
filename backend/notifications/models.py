from sqlalchemy import JSON, Boolean, Column, Date, DateTime, ForeignKey, Integer, String, UniqueConstraint

from database.base import Base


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
