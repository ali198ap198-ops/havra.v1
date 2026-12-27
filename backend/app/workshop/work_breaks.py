"""The open break of a person's day at work, for the clock on work orders
(work_order_service) as well as the one at the door (attendance_service)."""

import uuid

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.workshop.models import WorkBreakDB, WorkDayDB


def claim_person(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """Hold the person's attendance until the transaction ends, so that
    their days and breaks change one at a time. Taken before any row lock."""
    key = f"attendance:{tenant_id}:{user_id}"
    db.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0))))


def end_break(db: Session, tenant_id: uuid.UUID, user_id: uuid.UUID, at: datetime) -> WorkBreakDB | None:
    """End the person's break at `at`, if they are on one."""
    claim_person(db, tenant_id, user_id)
    current = db.scalar(
        select(WorkBreakDB)
        .join(WorkDayDB, (WorkDayDB.id == WorkBreakDB.work_day_id) & (WorkDayDB.tenant_id == WorkBreakDB.tenant_id))
        .where(WorkDayDB.tenant_id == tenant_id, WorkDayDB.user_id == user_id,
               WorkDayDB.ended_at.is_(None), WorkBreakDB.ended_at.is_(None))
    )
    if current is not None:
        current.ended_at = max(at, current.started_at)
        db.flush()
    return current
