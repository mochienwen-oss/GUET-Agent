from sqlalchemy import Column, DateTime, Integer, String

from database.base import Base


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
