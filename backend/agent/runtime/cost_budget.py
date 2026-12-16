"""P4：按用户日预算做请求前预留与事后结算（token 口径）。

当前只做 token 预算，不做金额：价格表涉及 provider/region/计价版本，未核实的
单价不能用来做“精确金额硬限额”。预算为 0 时完全关闭，不产生额外查询。

预留和结算使用数据库事务。用量未知时保留预留，避免低估开销。
"""
from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass

from core.config import settings

logger = logging.getLogger('uvicorn.error')


class BudgetExceeded(RuntimeError):
    def __init__(self, message, detail=None):
        super().__init__(message)
        self.detail = detail or {}


@dataclass(frozen=True)
class Reservation:
    id: str
    allowed: bool
    reason: str
    user_id: int | None
    estimated_input: int
    max_output: int


def reserve_call(*, purpose, estimated_input, max_output, user_id=None, run_id=None) -> Reservation:
    from datetime import datetime, time, timedelta
    from sqlalchemy import func, text
    from database.db import AgentBudgetDay, AgentBudgetReservation, AgentCall, AgentRun, SessionLocal
    budget = int(settings.agent_daily_token_budget or 0)
    reservation_id = uuid.uuid4().hex
    if budget <= 0:
        return Reservation(reservation_id, True, 'disabled', user_id, estimated_input, max_output)
    if not user_id:
        return Reservation(reservation_id, False, 'no_user', user_id, estimated_input, max_output)
    now = datetime.utcnow()
    day = now.date().isoformat()
    amount = int(estimated_input) + int(max_output)
    try:
        with SessionLocal() as db:
            dialect = db.get_bind().dialect.name
            if dialect == 'postgresql':
                db.execute(text('SELECT pg_advisory_xact_lock(:namespace, :owner)'),
                           {'namespace': 1196778837, 'owner': int(user_id)})
            elif dialect == 'sqlite':
                db.execute(text('BEGIN IMMEDIATE'))
            else:
                raise RuntimeError('预算账本需要 PostgreSQL 或 SQLite')
            row = db.get(AgentBudgetDay, (int(user_id), day))
            if row is None:
                since = datetime.combine(now.date(), time.min)
                previous = db.query(
                    func.coalesce(func.sum(AgentCall.input_tokens), 0)
                    + func.coalesce(func.sum(AgentCall.output_tokens), 0)
                ).join(AgentRun, AgentRun.run_id == AgentCall.run_id).filter(
                    AgentRun.user_id == int(user_id), AgentCall.kind == 'llm',
                    AgentCall.created_at >= since).scalar()
                row = AgentBudgetDay(user_id=int(user_id), day=day, used=int(previous or 0), reserved=0)
                db.add(row)
            expired = db.query(AgentBudgetReservation).filter(
                AgentBudgetReservation.user_id == int(user_id),
                AgentBudgetReservation.day == day,
                AgentBudgetReservation.status == 'reserved',
                AgentBudgetReservation.expires_at.isnot(None),
                AgentBudgetReservation.expires_at < now).all()
            for entry in expired:
                # 崩溃后无法确认是否已计费；按已用回收，宁可少放行也不超额。
                entry.status = 'expired'
                row.reserved = max(0, row.reserved - entry.amount)
                row.used += entry.amount
            if row.used + row.reserved + amount > budget:
                # 过期预留的回收必须落库，否则拒绝后仍会一直占着额度。
                db.commit()
                return Reservation(reservation_id, False, 'daily_budget', int(user_id), estimated_input, max_output)
            row.reserved += amount
            db.add(AgentBudgetReservation(
                id=reservation_id, user_id=int(user_id), day=day, amount=amount,
                status='reserved', run_id=run_id,
                expires_at=now + timedelta(seconds=max(60, int(settings.agent_budget_reservation_seconds)))))
            db.commit()
    except Exception as error:
        logger.warning('agent_budget_reservation_failed kind=%s', type(error).__name__)
        return Reservation(reservation_id, False, 'budget_unavailable', int(user_id), estimated_input, max_output)
    return Reservation(reservation_id, True, 'ok', int(user_id), estimated_input, max_output)


def settle_call(reservation: Reservation, usage=None) -> None:
    from sqlalchemy import text
    from database.db import AgentBudgetDay, AgentBudgetReservation, SessionLocal
    from llm.usage import normalize
    if reservation.reason != 'ok':
        return
    actual = normalize(usage)
    if actual.status != 'complete':
        return
    with SessionLocal() as db:
        dialect = db.get_bind().dialect.name
        if dialect == 'postgresql':
            db.execute(text('SELECT pg_advisory_xact_lock(:namespace, :owner)'),
                       {'namespace': 1196778837, 'owner': reservation.user_id})
        elif dialect == 'sqlite':
            db.execute(text('BEGIN IMMEDIATE'))
        entry = db.get(AgentBudgetReservation, reservation.id)
        if entry is None or entry.status not in ('reserved', 'expired'):
            return
        row = db.get(AgentBudgetDay, (entry.user_id, entry.day))
        if entry.status == 'reserved':
            row.reserved -= entry.amount
        else:
            # 过期时已按预留额计入已用；迟到的完整用量替换该估算值。
            row.used -= entry.amount
        row.used += actual.input_tokens + actual.output_tokens
        entry.status = 'settled'
        db.commit()
